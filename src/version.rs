use crate::{Api, Shared, bearer};
use axum::{
    Json,
    extract::State,
    http::{HeaderMap, StatusCode},
};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{fs::File, io, sync::OnceLock};

fn binary_hash() -> io::Result<String> {
    // /proc/self/exe still refers to the running image after an atomic upgrade.
    #[cfg(target_os = "linux")]
    let mut file = File::open("/proc/self/exe")?;
    #[cfg(windows)]
    let mut file = File::open(std::env::current_exe()?)?;
    let mut digest = Sha256::new();
    io::copy(&mut file, &mut digest)?;
    Ok(format!("{:x}", digest.finalize()))
}

pub fn info() -> Value {
    static HASH: OnceLock<Option<String>> = OnceLock::new();
    json!({
        "version": env!("CARGO_PKG_VERSION"),
        "revision": env!("NEXT_REVISION"),
        "sha256": HASH.get_or_init(|| binary_hash().ok()),
    })
}

pub async fn read(
    State(agent): State<Shared>,
    headers: HeaderMap,
) -> Api<impl axum::response::IntoResponse> {
    if bearer(&headers)? != agent.admin {
        return Err(StatusCode::FORBIDDEN);
    }
    // First use reads the binary. Keep file I/O off the single-threaded input loop.
    let build = tokio::task::spawn_blocking(info)
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;
    Ok(([("cache-control", "no-store")], Json(build)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Agent, Backend};
    use std::{sync::Arc, time::Duration};
    use tokio::sync::Mutex;

    #[tokio::test]
    async fn only_operator_can_read_build_without_opening_a_lease() {
        let agent = Arc::new(Agent {
            admin: "operator".into(),
            backend: Backend::detect(true).unwrap(),
            default_mbps: None,
            lifetime: Duration::from_secs(30),
            lease: Mutex::default(),
        });
        let get = |headers| read(State(agent.clone()), headers);
        assert!(matches!(
            get(HeaderMap::new()).await,
            Err(StatusCode::UNAUTHORIZED)
        ));
        let mut headers = HeaderMap::new();
        headers.insert("authorization", "Bearer wrong".parse().unwrap());
        assert!(matches!(
            get(headers.clone()).await,
            Err(StatusCode::FORBIDDEN)
        ));
        headers.insert("authorization", "Bearer operator".parse().unwrap());
        assert!(get(headers).await.is_ok());
        assert!(agent.lease.lock().await.is_none());
        let data = info();
        assert_eq!(data["version"], env!("CARGO_PKG_VERSION"));
        assert_eq!(data["sha256"].as_str().unwrap().len(), 64);
        assert!(!data.to_string().contains("operator"));
    }
}
