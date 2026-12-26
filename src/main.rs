mod backend;
#[cfg(target_os = "linux")]
mod desktop;
mod input;
mod session;
mod version;

use axum::{
    Json, Router,
    body::Bytes,
    extract::{ConnectInfo, DefaultBodyLimit, Path, State},
    http::{HeaderMap, StatusCode},
    response::{Html, IntoResponse, Redirect},
    routing::{delete, get, post},
};
use backend::Backend;
use input::Input;
use serde::Deserialize;
use serde_json::{Value, json};
use session::{Lease, Request, VideoOffer};
use std::{
    net::{Ipv4Addr, SocketAddr, SocketAddrV4},
    sync::Arc,
    time::Duration,
};
use tokio::sync::{Mutex, mpsc, oneshot};

type Api<T> = Result<T, StatusCode>;
struct Agent {
    admin: String,
    lifetime: Duration,
    backend: Backend,
    default_mbps: Option<u8>,
    lease: Mutex<Option<Lease>>,
}
type Shared = Arc<Agent>;

fn bearer(headers: &HeaderMap) -> Api<&str> {
    headers
        .get("authorization")
        .and_then(|h| h.to_str().ok())
        .and_then(|s| s.strip_prefix("Bearer "))
        .ok_or(StatusCode::UNAUTHORIZED)
}

async fn status(State(agent): State<Shared>) -> Json<Value> {
    let slot = agent.lease.lock().await;
    let occupied = slot.as_ref().is_some_and(|lease| !lease.done.is_finished());
    Json(json!({
        "occupied": occupied, "leaseSeconds": agent.lifetime.as_secs(),
        "defaultVideoMbps": agent.default_mbps
    }))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OpenRequest {}

async fn open(State(agent): State<Shared>, headers: HeaderMap, body: Bytes) -> Api<Json<Value>> {
    if bearer(&headers)? != agent.admin {
        return Err(StatusCode::FORBIDDEN);
    }
    let mut slot = agent.lease.lock().await;
    if slot.as_ref().is_some_and(|l| !l.done.is_finished()) {
        return Err(StatusCode::CONFLICT);
    }
    if !body.is_empty() {
        serde_json::from_slice::<OpenRequest>(&body).map_err(|_| StatusCode::BAD_REQUEST)?;
    }
    let lease = Lease::new(agent.lifetime, agent.backend);
    let response = json!({"id":lease.id.to_string(), "capability":lease.secret, "leaseSeconds":agent.lifetime.as_secs()});
    *slot = Some(lease);
    Ok(Json(response))
}

async fn access(agent: &Agent, id: &str, headers: &HeaderMap) -> Api<mpsc::Sender<Request>> {
    let token = bearer(headers)?;
    let slot = agent.lease.lock().await;
    let lease = slot
        .as_ref()
        .filter(|l| {
            l.stop.is_some()
                && !l.done.is_finished()
                && tokio::time::Instant::now() < *l.deadline.borrow()
                && l.id.to_string() == id
                && l.secret == token
        })
        .ok_or(StatusCode::FORBIDDEN)?;
    Ok(lease.requests.clone())
}

async fn offer(
    State(agent): State<Shared>,
    Path(id): Path<String>,
    ConnectInfo(source): ConnectInfo<SocketAddr>,
    headers: HeaderMap,
    Json(mut body): Json<VideoOffer>,
) -> Api<Json<Value>> {
    let tx = access(&agent, &id, &headers).await?;
    body.default_mbps = agent.default_mbps;
    let (reply, answer) = oneshot::channel();
    tx.try_send(Request::Offer(body, source.ip(), reply))
        .map_err(|_| StatusCode::CONFLICT)?;
    let answer = answer
        .await
        .map_err(|_| StatusCode::BAD_GATEWAY)?
        .map_err(|_| StatusCode::CONFLICT)?;
    Ok(Json(json!({
        "type": "answer",
        "sdp": answer.media.sdp,
        "monitors": answer.media.monitors,
        "selected": answer.media.selected,
        "stream": answer.stream,
        "smoothMode": true,
        "videoRatesMbps": input::VIDEO_RATES_MBPS,
        "defaultVideoMbps": agent.default_mbps,
        "followNumLock": true,
    })))
}

// Initial streams accept the original input format. Each switch binds input to a fresh stream.
#[derive(Deserialize)]
#[serde(untagged)]
enum StreamInput {
    Bound { stream: uuid::Uuid, event: Input },
    Initial(Input),
}

async fn input(
    State(agent): State<Shared>,
    Path(id): Path<String>,
    headers: HeaderMap,
    Json(body): Json<StreamInput>,
) -> Api<StatusCode> {
    let tx = access(&agent, &id, &headers).await?;
    let (stream, event) = match body {
        StreamInput::Bound { stream, event } => (Some(stream), event),
        StreamInput::Initial(event) => (None, event),
    };
    if !event.valid() {
        return Err(StatusCode::BAD_REQUEST);
    }
    let (reply, done) = oneshot::channel();
    tx.try_send(Request::Input(event, stream, reply))
        .map_err(|_| StatusCode::CONFLICT)?;
    done.await
        .map_err(|_| StatusCode::GONE)?
        .map_err(|_| StatusCode::CONFLICT)?;
    Ok(StatusCode::NO_CONTENT)
}

async fn revoke(
    State(agent): State<Shared>,
    Path(id): Path<String>,
    headers: HeaderMap,
) -> Api<StatusCode> {
    if bearer(&headers)? != agent.admin {
        return Err(StatusCode::FORBIDDEN);
    }
    let mut slot = agent.lease.lock().await;
    if let Some(lease) = slot.as_mut().filter(|l| l.id.to_string() == id) {
        if let Some(stop) = lease.stop.take() {
            let _ = stop.send(());
        }
        // 等待期间保留租约占用，调用方断开也不能让下一份租约提前进入。
        let closed = (&mut lease.done).await.unwrap_or(false);
        *slot = None;
        if !closed {
            return Err(StatusCode::BAD_GATEWAY);
        }
    }
    Ok(StatusCode::NO_CONTENT)
}

fn tailnet_endpoint(value: &str) -> Result<SocketAddrV4, &'static str> {
    let addr = value
        .parse::<SocketAddrV4>()
        .map_err(|_| "需要 IPv4 地址和端口")?;
    let [a, b, _, _] = addr.ip().octets();
    if a != 100 || !(64..128).contains(&b) || addr.port() == 0 {
        return Err("实机入口需要使用 Tailscale IPv4 地址和非零端口");
    }
    Ok(addr)
}

fn render_desktop(
    host: &str,
    device_id: &str,
    title: &str,
    backend: Backend,
    lab: bool,
    fleet: Option<&str>,
) -> String {
    include_str!("../web/index.html")
        .replace("{{viewer}}", include_str!("../web/viewer.html"))
        .replace("{{overview}}", fleet.unwrap_or("#overview"))
        .replace("{{files_base}}", fleet.unwrap_or("/"))
        .replace(
            "{{has_fleet}}",
            if fleet.is_some() { "true" } else { "false" },
        )
        .replace("{{style}}", include_str!("../web/workbench.css"))
        .replace("{{script}}", include_str!("../web/workbench.js"))
        .replace("{{logo}}", include_str!("../web/logo.svg"))
        .replace("{{host}}", if lab { "实验桌面" } else { host })
        .replace("{{device_id}}", device_id)
        .replace("{{platform}}", backend.label())
        .replace("{{target}}", title)
        .replace("{{live}}", if lab { "false" } else { "true" })
}

fn default_rate(value: Option<&str>) -> Result<Option<u8>, &'static str> {
    value
        .map(|raw| {
            raw.parse::<u8>()
                .ok()
                .filter(|rate| input::VIDEO_RATES_MBPS.contains(rate))
                .ok_or("SCREEN_CONTROL_NEXT_DEFAULT_MBPS 仅支持 10、15 或 20")
        })
        .transpose()
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    if std::env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--version")) {
        println!("{}", version::info());
        return Ok(());
    }
    let lab = std::env::var("SCREEN_CONTROL_NEXT_LAB").as_deref() == Ok("1");
    let backend = Backend::detect(lab)?;
    let address = if lab {
        SocketAddrV4::new(Ipv4Addr::LOCALHOST, 8080)
    } else {
        tailnet_endpoint(&std::env::var("SCREEN_CONTROL_NEXT_LISTEN")?)?
    };
    let admin = std::fs::read_to_string(std::env::var("SCREEN_CONTROL_NEXT_ADMIN_FILE")?)?;
    let admin = admin.trim();
    if admin.len() < 32 {
        return Err("操作凭据太短".into());
    }
    let ttl: u64 = std::env::var("SCREEN_CONTROL_NEXT_TTL")
        .unwrap_or_else(|_| "300".into())
        .parse()?;
    if !(2..=300).contains(&ttl) {
        return Err("租约有效期需为 2 至 300 秒".into());
    }
    let agent = Arc::new(Agent {
        admin: admin.to_owned(),
        backend,
        default_mbps: default_rate(
            std::env::var("SCREEN_CONTROL_NEXT_DEFAULT_MBPS")
                .ok()
                .as_deref(),
        )?,
        lifetime: Duration::from_secs(ttl),
        lease: Mutex::default(),
    });
    #[cfg(target_os = "linux")]
    let host = std::fs::read_to_string("/proc/sys/kernel/hostname")?;
    #[cfg(windows)]
    let host = std::env::var("COMPUTERNAME")?;
    let device_id = host.trim().to_ascii_lowercase().replace('_', "-");
    let title = if lab {
        "Wayland 控屏实验".to_string()
    } else {
        let name = host.trim();
        if name.is_empty()
            || !name
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'-' | b'_'))
        {
            return Err("无效的主机名称".into());
        }
        format!("{name} 实机控屏")
    };
    let fleet = if lab {
        None
    } else {
        std::env::var("SCREEN_CONTROL_NEXT_FLEET")
            .ok()
            .as_deref()
            .map(tailnet_endpoint)
            .transpose()?
            .map(|address| format!("http://{address}/"))
    };
    let html = render_desktop(
        host.trim(),
        &device_id,
        &title,
        backend,
        lab,
        fleet.as_deref(),
    );
    let desktop_page = (
        [
            ("cache-control", "no-store"),
            ("x-frame-options", "DENY"),
            ("referrer-policy", "no-referrer"),
        ],
        Html(html),
    );
    let landing = desktop_page.clone();
    let app = Router::new()
        .route(
            "/",
            get(move || async move {
                match fleet {
                    Some(url) => {
                        ([("cache-control", "no-store")], Redirect::temporary(&url)).into_response()
                    }
                    None => landing.into_response(),
                }
            }),
        )
        .route("/desktop", get(move || async move { desktop_page }))
        .route("/status", get(status))
        .route("/version", get(version::read))
        .route("/session", post(open))
        .route("/session/{id}", delete(revoke))
        .route("/session/{id}/offer", post(offer))
        .route("/session/{id}/input", post(input))
        .layer(DefaultBodyLimit::max(64 * 1024))
        .with_state(agent.clone());
    let listener = tokio::net::TcpListener::bind(address).await?;
    let service = app.into_make_service_with_connect_info::<SocketAddr>();
    #[cfg(target_os = "linux")]
    {
        use tokio::signal::unix::{SignalKind, signal};
        let mut terminate = signal(SignalKind::terminate())?;
        axum::serve(listener, service)
            .with_graceful_shutdown(async move {
                tokio::select! {
                    _ = terminate.recv() => {},
                    _ = tokio::signal::ctrl_c() => {},
                }
            })
            .await?;
        if let Some(mut lease) = agent.lease.lock().await.take() {
            if let Some(stop) = lease.stop.take() {
                let _ = stop.send(());
            }
            let _ = lease.done.await;
        }
    }
    #[cfg(windows)]
    axum::serve(listener, service).await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_rate_is_host_configuration() {
        assert_eq!(default_rate(None), Ok(None));
        for rate in input::VIDEO_RATES_MBPS {
            assert_eq!(default_rate(Some(&rate.to_string())), Ok(Some(rate)));
        }
        for bad in ["", "0", "-1", "21", "20 Mbps"] {
            assert!(default_rate(Some(bad)).is_err());
        }
        let offer: VideoOffer =
            serde_json::from_str(r#"{"sdp":"test","defaultVideoMbps":200}"#).unwrap();
        assert_eq!(offer.default_mbps, None);
    }

    fn headers(secret: &str) -> HeaderMap {
        let mut headers = HeaderMap::new();
        headers.insert("authorization", format!("Bearer {secret}").parse().unwrap());
        headers
    }

    #[test]
    fn private_endpoints_require_an_explicit_port_and_tailnet_address() {
        for bad in [
            "127.0.0.1:1",
            "100.63.255.255:80",
            "100.128.0.1:443",
            "100.64.0.1:0",
            "host:80",
            "100.64.0.1",
        ] {
            assert!(tailnet_endpoint(bad).is_err(), "{bad}");
        }
        assert!(tailnet_endpoint("100.64.0.20:8445").is_ok());
    }

    #[test]
    fn standalone_page_has_no_external_portal_fallback() {
        let render = |fleet| {
            render_desktop(
                "Test_PC",
                "test-pc",
                "Test",
                Backend::detect(true).unwrap(),
                false,
                fleet,
            )
        };
        let page = render(None);
        assert!(page.contains(r#"data-has-fleet="false""#));
        assert!(page.contains(r##"href="#overview""##));
        assert!(!page.contains(r#"href="http"#));
        assert!(!page.contains("{{"));
        let page = render(Some("http://100.64.0.20:8445/"));
        assert!(page.contains(r#"data-has-fleet="true""#));
        assert!(page.contains(r#"href="http://100.64.0.20:8445/devices/test-pc/files""#));
    }

    #[tokio::test]
    async fn cancelling_revoke_keeps_the_slot_until_worker_exits() {
        let mut lease = Lease::new(Duration::from_secs(30), Backend::detect(true).unwrap());
        let original = lease.done;
        let (finish, exit) = oneshot::channel();
        lease.done = tokio::spawn(async move {
            let closed = original.await.unwrap();
            exit.await.unwrap();
            closed
        });
        let id = lease.id.to_string();
        let token = lease.secret.clone();
        let agent = Arc::new(Agent {
            admin: "operator".into(),
            backend: Backend::detect(true).unwrap(),
            default_mbps: None,
            lifetime: Duration::from_secs(30),
            lease: Mutex::new(Some(lease)),
        });
        let interrupted = tokio::time::timeout(
            Duration::from_millis(20),
            revoke(State(agent.clone()), Path(id.clone()), headers("operator")),
        )
        .await;
        assert!(interrupted.is_err());
        assert_eq!(
            open(State(agent.clone()), headers("operator"), Bytes::new())
                .await
                .unwrap_err(),
            StatusCode::CONFLICT
        );
        assert_eq!(
            access(&agent, &id, &headers(&token)).await.unwrap_err(),
            StatusCode::FORBIDDEN
        );
        finish.send(()).unwrap();
        assert_eq!(
            revoke(State(agent.clone()), Path(id), headers("operator"))
                .await
                .unwrap(),
            StatusCode::NO_CONTENT
        );
        assert!(agent.lease.lock().await.is_none());
    }
}
