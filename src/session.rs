use crate::{backend::Backend, input::Input};
#[cfg(target_os = "linux")]
use crate::{desktop::Desktop, input::Seat};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use std::{net::IpAddr, process::Stdio, time::Duration};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    process::{Child, ChildStdin, ChildStdout, Command},
    sync::{mpsc, oneshot, watch},
    task::JoinHandle,
    time::{Instant, timeout},
};
use uuid::Uuid;

#[derive(Deserialize, Serialize)]
pub struct Monitor {
    pub id: String,
    pub label: String,
}

#[derive(Deserialize, Serialize)]
pub struct MediaAnswer {
    pub sdp: String,
    pub monitors: Vec<Monitor>,
    pub selected: String,
}

pub struct OfferReply {
    pub media: MediaAnswer,
    pub stream: Option<Uuid>,
}

#[derive(Deserialize, Serialize)]
pub struct VideoOffer {
    sdp: String,
    monitor: Option<String>,
    #[serde(default, rename = "adaptiveVideo")]
    adaptive_video: bool,
    // Only the authenticated host sets the initial rate sent to the media worker.
    #[serde(skip_deserializing, rename = "defaultVideoMbps")]
    pub default_mbps: Option<u8>,
}

pub enum Request {
    Offer(VideoOffer, IpAddr, oneshot::Sender<Result<OfferReply, ()>>),
    Input(Input, Option<Uuid>, oneshot::Sender<Result<(), ()>>),
}
pub struct Lease {
    pub id: Uuid,
    pub secret: String,
    pub requests: mpsc::Sender<Request>,
    pub stop: Option<oneshot::Sender<()>>,
    pub deadline: watch::Receiver<Instant>,
    pub done: JoinHandle<bool>,
}

impl Lease {
    pub fn new(lifetime: Duration, backend: Backend) -> Self {
        let (requests, receiver) = mpsc::channel(8);
        let (stop, cancelled) = oneshot::channel();
        let (activity, deadline) = watch::channel(Instant::now() + lifetime);
        Self {
            id: Uuid::new_v4(),
            secret: Uuid::new_v4().to_string(),
            requests,
            stop: Some(stop),
            deadline,
            // EIS 事件转换器限单线程使用，每个独占租约拥有一个可取消的运行循环。
            done: tokio::task::spawn_blocking(move || {
                tokio::runtime::Builder::new_current_thread()
                    .enable_all()
                    .build()
                    .expect("无法创建租约运行循环")
                    .block_on(run(receiver, cancelled, activity, lifetime, backend))
            }),
        }
    }
}

type MediaResult<T> = Result<T, Box<dyn std::error::Error + Send + Sync>>;

struct Worker {
    child: Child,
    stdin: Option<ChildStdin>,
    replies: BufReader<ChildStdout>,
}

impl Worker {
    fn start(script: &str, args: &[String]) -> MediaResult<Self> {
        let python = std::env::var_os("SCREEN_CONTROL_NEXT_PYTHON").unwrap_or_else(|| {
            if cfg!(windows) {
                "python.exe".into()
            } else {
                "python3".into()
            }
        });
        let mut child = Command::new(python)
            .args(["-u", "-c", script])
            .args(args)
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .kill_on_drop(true)
            .spawn()?;
        let stdin = child.stdin.take().ok_or("媒体进程缺少输入")?;
        let replies = BufReader::new(child.stdout.take().ok_or("媒体进程缺少输出")?);
        Ok(Self {
            child,
            stdin: Some(stdin),
            replies,
        })
    }

    async fn exchange<T: DeserializeOwned>(&mut self, request: &impl Serialize) -> MediaResult<T> {
        let mut line = serde_json::to_vec(request)?;
        line.push(b'\n');
        self.stdin
            .as_mut()
            .ok_or("媒体进程已停止")?
            .write_all(&line)
            .await?;
        let mut answer = String::new();
        if self.replies.read_line(&mut answer).await? == 0 {
            return Err("媒体工作器已退出".into());
        }
        Ok(serde_json::from_str(&answer)?)
    }

    async fn stop(&mut self) -> bool {
        // EOF lets ordinary-user input backends release held keys before exit.
        drop(self.stdin.take());
        match timeout(Duration::from_secs(2), self.child.wait()).await {
            Ok(Ok(status)) => status.success(),
            _ => self.child.kill().await.is_ok(),
        }
    }
}

struct Runtime {
    activity: watch::Sender<Instant>,
    idle_limit: Duration,
    backend: Backend,
    #[cfg(target_os = "linux")]
    desktop: Option<Desktop>,
    #[cfg(target_os = "linux")]
    seat: Option<Seat>,
    worker: Option<Worker>,
    monitor_ids: Vec<String>,
    stream: Option<Uuid>,
}

impl Runtime {
    async fn serve(&mut self, rx: &mut mpsc::Receiver<Request>) {
        #[cfg(target_os = "linux")]
        if matches!(self.backend, Backend::Wayland(_))
            && std::env::var("SCREEN_CONTROL_NEXT_LAB").as_deref() != Ok("1")
            && std::env::var("SCREEN_CONTROL_NEXT_SHARE_LOCK_SCREEN").as_deref() != Ok("1")
        {
            if let Err(err) = Desktop::while_unlocked(self.handle(rx)).await {
                eprintln!("桌面会话已关闭：{err}");
            }
            return;
        }
        self.handle(rx).await;
    }

    async fn negotiate(&mut self, offer: VideoOffer, source: IpAddr) -> MediaResult<MediaAnswer> {
        #[cfg(windows)]
        let _ = source;
        let (script, args) = match self.backend {
            #[cfg(target_os = "linux")]
            Backend::Wayland(output) => {
                let desktop = Desktop::open(output, offer.monitor.as_deref()).await?;
                let mut args = vec![desktop.node.to_string()];
                if desktop.virtual_output {
                    args.extend([desktop.size.0.to_string(), desktop.size.1.to_string()]);
                }
                self.desktop = Some(desktop);
                let script = concat!(
                    include_str!("../media/linux_video.py"),
                    "\n",
                    include_str!("../media/answer.py")
                );
                (script, args)
            }
            #[cfg(target_os = "linux")]
            Backend::X11 => {
                // Jammy libnice needs the actual signalling peer for mDNS host candidates.
                let args = match source {
                    IpAddr::V4(ip)
                        if ip.octets()[0] == 100 && (64..128).contains(&ip.octets()[1]) =>
                    {
                        vec![ip.to_string()]
                    }
                    _ => Vec::new(),
                };
                let script = concat!(
                    include_str!("../media/linux_video.py"),
                    "\n",
                    include_str!("../media/x11.py")
                );
                (script, args)
            }
            #[cfg(windows)]
            Backend::Windows => (include_str!("../media/windows.py"), Vec::new()),
        };
        let worker = self.worker.insert(Worker::start(script, &args)?);

        #[cfg(target_os = "linux")]
        if let Some(desktop) = &self.desktop {
            let sdp = worker.exchange(&offer).await?;
            self.seat = Some(desktop.open_seat().await?);
            return Ok(MediaAnswer {
                sdp,
                monitors: desktop
                    .monitors
                    .iter()
                    .map(|name| Monitor {
                        id: name.clone(),
                        label: name.clone(),
                    })
                    .collect(),
                selected: desktop.selected.clone(),
            });
        }
        worker.exchange(&offer).await
    }

    async fn input(&mut self, event: Input) -> MediaResult<()> {
        #[cfg(target_os = "linux")]
        if !matches!(event, Input::Quality { .. })
            && let (Some(seat), Some(desktop)) = (&mut self.seat, &self.desktop)
        {
            let toggle = match &event {
                Input::KeyEvent {
                    num_lock: Some(wanted),
                    ..
                } => desktop.num_lock().await? != *wanted,
                _ => false,
            };
            return seat.send(event, toggle);
        }
        if matches!(event, Input::Activity) {
            return Ok(());
        }
        let worker = self.worker.as_mut().ok_or("尚未收到媒体协商")?;
        let accepted: bool = timeout(Duration::from_secs(2), worker.exchange(&event)).await??;
        if !accepted {
            return Err("目标桌面拒绝输入".into());
        }
        Ok(())
    }

    async fn handle(&mut self, rx: &mut mpsc::Receiver<Request>) {
        let mut legacy_default = None;
        loop {
            let request = match &mut self.worker {
                Some(worker) => tokio::select! {
                    biased;
                    _ = worker.child.wait() => return,
                    request = rx.recv() => request,
                },
                None => rx.recv().await,
            };
            let Some(request) = request else {
                return;
            };
            match request {
                Request::Offer(offer, source, reply) => {
                    let switching = self.worker.is_some();
                    if switching
                        && !offer
                            .monitor
                            .as_ref()
                            .is_some_and(|id| self.monitor_ids.contains(id))
                    {
                        let _ = reply.send(Err(()));
                        continue;
                    }
                    if switching && !self.close_media().await {
                        return;
                    }
                    // Older portal clients only send a smooth on/off toggle.
                    legacy_default = if offer.adaptive_video {
                        None
                    } else {
                        offer.default_mbps
                    };
                    match timeout(Duration::from_secs(15), self.negotiate(offer, source)).await {
                        Ok(Ok(media)) => {
                            self.monitor_ids =
                                media.monitors.iter().map(|m| m.id.clone()).collect();
                            self.stream = switching.then(Uuid::new_v4);
                            self.activity.send_replace(Instant::now() + self.idle_limit);
                            if reply
                                .send(Ok(OfferReply {
                                    media,
                                    stream: self.stream,
                                }))
                                .is_err()
                            {
                                return;
                            }
                        }
                        Ok(Err(err)) => {
                            eprintln!("媒体协商失败：{err}");
                            return;
                        }
                        Err(_) => {
                            eprintln!("媒体协商超时");
                            return;
                        }
                    }
                }
                Request::Input(mut event, stream, reply) => {
                    if self.worker.is_none() || stream != self.stream {
                        let _ = reply.send(Err(()));
                        continue;
                    }
                    // Network feedback isn't user interaction and must not extend a lease.
                    if let Input::Quality {
                        smooth: false,
                        mbps,
                        automatic: false,
                    } = &mut event
                    {
                        *mbps = mbps.or(legacy_default);
                    }
                    let active = event.counts_as_activity();
                    if let Err(err) = self.input(event).await {
                        eprintln!("输入失败：{err}");
                        return;
                    }
                    if active {
                        self.activity.send_replace(Instant::now() + self.idle_limit);
                    }
                    let _ = reply.send(Ok(()));
                }
            }
        }
    }

    async fn close_media(&mut self) -> bool {
        let mut ok = true;
        #[cfg(target_os = "linux")]
        drop(self.seat.take());
        // Retain the child across this await so revocation during a switch can finish cleanup.
        if let Some(worker) = &mut self.worker {
            ok = worker.stop().await;
            self.worker = None;
        }
        #[cfg(target_os = "linux")]
        if let Some(desktop) = self.desktop.take() {
            ok &= matches!(
                timeout(Duration::from_secs(3), desktop.stop()).await,
                Ok(Ok(()))
            );
        }
        ok
    }
}

async fn run(
    mut rx: mpsc::Receiver<Request>,
    stop: oneshot::Receiver<()>,
    activity: watch::Sender<Instant>,
    idle_limit: Duration,
    backend: Backend,
) -> bool {
    let deadline = activity.subscribe();
    let idle = async {
        loop {
            let until = *deadline.borrow();
            if Instant::now() >= until {
                return;
            }
            tokio::time::sleep_until(until).await;
        }
    };
    let mut runtime = Runtime {
        activity,
        idle_limit,
        backend,
        #[cfg(target_os = "linux")]
        desktop: None,
        #[cfg(target_os = "linux")]
        seat: None,
        worker: None,
        monitor_ids: Vec::new(),
        stream: None,
    };
    tokio::select! {
        biased;
        _ = stop => {},
        _ = idle => {},
        _ = runtime.serve(&mut rx) => {},
    }
    drop(rx);
    runtime.close_media().await
}
