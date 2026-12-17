use crate::{backend::WaylandOutput, input::Seat};
use futures_util::StreamExt;
use std::collections::HashMap;
use zbus::{
    Connection, Proxy,
    zvariant::{OwnedObjectPath, OwnedValue, Value},
};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error + Send + Sync>>;
const REMOTE: &str = "org.gnome.Mutter.RemoteDesktop";
const CAST: &str = "org.gnome.Mutter.ScreenCast";
const REMOTE_SESSION: &str = "org.gnome.Mutter.RemoteDesktop.Session";

// org.gnome.Mutter.DisplayConfig.GetResources reports GPU outputs and their active CRTCs.
type Properties = HashMap<String, OwnedValue>;
type Crtc = (u32, i64, i32, i32, i32, i32, i32, u32, Vec<u32>, Properties);
type Output = (
    u32,
    i64,
    i32,
    Vec<u32>,
    String,
    Vec<u32>,
    Vec<u32>,
    Properties,
);
type Mode = (u32, i64, u32, u32, f64, u32);
type Resources = (u32, Vec<Crtc>, Vec<Output>, Vec<Mode>, i32, i32);

type MonitorSpec = (String, String, String, String);
type MonitorMode = (String, i32, i32, f64, f64, Vec<f64>, Properties);
type LogicalMonitor = (i32, i32, f64, u32, bool, Vec<MonitorSpec>, Properties);
type CurrentState = (
    u32,
    Vec<(MonitorSpec, Vec<MonitorMode>, Properties)>,
    Vec<LogicalMonitor>,
    Properties,
);

async fn logical_connectors(connection: &Connection) -> Result<Vec<String>> {
    let name = "org.gnome.Mutter.DisplayConfig";
    let config = Proxy::new(connection, name, "/org/gnome/Mutter/DisplayConfig", name).await?;
    let (_, _, mut monitors, _): CurrentState = config.call("GetCurrentState", &()).await?;
    monitors.sort_by_key(|(_, _, _, _, primary, _, _)| !primary);
    // Mirrored outputs share one logical desktop and one input region.
    Ok(monitors
        .into_iter()
        .filter_map(|(_, _, _, _, _, outputs, _)| outputs.into_iter().next().map(|spec| spec.0))
        .collect())
}

async fn physical_connectors(connection: &Connection) -> Result<Vec<String>> {
    let name = "org.gnome.Mutter.DisplayConfig";
    let config = Proxy::new(connection, name, "/org/gnome/Mutter/DisplayConfig", name).await?;
    let (_, _, outputs, _, _, _): Resources = config.call("GetResources", &()).await?;
    let mut physical_present = false;
    let mut connectors = Vec::new();
    for (_, _, crtc, _, name, _, _, properties) in outputs {
        let kind = <&str>::try_from(properties.get("connector-type").ok_or("显示接口类型缺失")?)?;
        if matches!(kind, "VIRTUAL" | "WRITEBACK" | "Meta") {
            continue;
        }
        physical_present = true;
        if crtc < 0 {
            continue;
        }
        if bool::try_from(properties.get("primary").ok_or("显示接口的主屏标记缺失")?)? {
            connectors.insert(0, name);
        } else {
            connectors.push(name);
        }
    }
    if physical_present && connectors.is_empty() {
        return Err("实体屏已连接但未启用，请先在目标设备启用显示输出".into());
    }
    Ok(connectors)
}

pub struct Desktop {
    connection: Connection,
    session: OwnedObjectPath,
    mapping: String,
    pub monitors: Vec<String>,
    pub selected: String,
    pub node: u32,
    pub virtual_output: bool,
    pub size: (i32, i32),
}

impl Desktop {
    async fn screen_saver(bus: &Connection) -> zbus::Result<Proxy<'_>> {
        Proxy::new(
            bus,
            "org.gnome.ScreenSaver",
            "/org/gnome/ScreenSaver",
            "org.gnome.ScreenSaver",
        )
        .await
    }

    pub async fn while_unlocked<F: std::future::Future<Output = ()>>(work: F) -> Result<()> {
        let bus = Connection::session().await?;
        let saver = Self::screen_saver(&bus).await?;
        let mut changes = saver.receive_signal("ActiveChanged").await?;
        if saver.call::<_, _, bool>("GetActive", &()).await? {
            return Err("请先在目标设备解锁桌面".into());
        }
        tokio::pin!(work);
        loop {
            tokio::select! {
                biased;
                signal = changes.next() => {
                    let signal = signal.ok_or("锁屏状态连接已关闭")?;
                    if signal.body().deserialize::<bool>()? {
                        return Err("目标桌面已锁定".into());
                    }
                }
                () = &mut work => return Ok(()),
            }
        }
    }

    pub async fn open(output: WaylandOutput, requested: Option<&str>) -> Result<Self> {
        // 每份租约使用独立的总线连接。连接关闭时 Mutter 释放对应采集和输入设备。
        let connection = Connection::session().await?;
        let monitors = match output {
            WaylandOutput::Primary => logical_connectors(&connection).await.unwrap_or_default(),
            WaylandOutput::PhysicalOrVirtual => physical_connectors(&connection).await?,
            WaylandOutput::Virtual1440p => Vec::new(),
        };
        let connector = match requested {
            Some(id) => Some(
                monitors
                    .iter()
                    .find(|m| m.as_str() == id)
                    .ok_or("所选显示器已断开")?
                    .clone(),
            ),
            None => monitors
                .first()
                .cloned()
                .or_else(|| (output == WaylandOutput::Primary).then(String::new)),
        };
        let manager = Proxy::new(
            &connection,
            REMOTE,
            "/org/gnome/Mutter/RemoteDesktop",
            REMOTE,
        )
        .await?;
        let session: OwnedObjectPath = manager.call("CreateSession", &()).await?;
        let input = Proxy::new(&connection, REMOTE, &*session, REMOTE_SESSION).await?;
        let session_id: String = input.get_property("SessionId").await?;
        let manager = Proxy::new(&connection, CAST, "/org/gnome/Mutter/ScreenCast", CAST).await?;
        let options = HashMap::from([("remote-desktop-session-id", Value::from(session_id))]);
        let capture: OwnedObjectPath = manager.call("CreateSession", &(options,)).await?;
        let capture = Proxy::new(
            &connection,
            CAST,
            &*capture,
            "org.gnome.Mutter.ScreenCast.Session",
        )
        .await?;
        let options = HashMap::<&str, Value>::new();
        let stream: OwnedObjectPath = if let Some(name) = &connector {
            capture.call("RecordMonitor", &(name, options)).await?
        } else {
            capture.call("RecordVirtual", &(options,)).await?
        };
        let monitor = Proxy::new(
            &connection,
            CAST,
            &*stream,
            "org.gnome.Mutter.ScreenCast.Stream",
        )
        .await?;
        let parameters: HashMap<String, OwnedValue> = monitor.get_property("Parameters").await?;
        let size: (i32, i32) = if connector.is_none() {
            (2560, 1440)
        } else {
            parameters
                .get("size")
                .ok_or("显示器缺少尺寸")?
                .try_clone()?
                .try_into()?
        };
        if size.0 <= 0 || size.1 <= 0 {
            return Err("显示器尺寸无效".into());
        }
        let mapping = parameters.get("mapping-id").ok_or("显示器缺少输入映射")?;
        let mapping = <&str>::try_from(mapping)?;
        let mut nodes = monitor.receive_signal("PipeWireStreamAdded").await?;
        input.call::<_, _, ()>("Start", &()).await?;
        let node = nodes
            .next()
            .await
            .ok_or("采集会话已关闭")?
            .body()
            .deserialize::<u32>()?;
        Ok(Self {
            connection,
            session,
            mapping: mapping.to_owned(),
            virtual_output: connector.is_none(),
            selected: connector.unwrap_or_default(),
            monitors,
            node,
            size,
        })
    }

    pub async fn num_lock(&self) -> Result<bool> {
        let session = Proxy::new(&self.connection, REMOTE, &*self.session, REMOTE_SESSION).await?;
        Ok(session.get_property("NumLockState").await?)
    }

    // A virtual monitor acquires its EIS region only after PipeWire negotiates its size.
    pub async fn open_seat(&self) -> Result<Seat> {
        let input = Proxy::new(&self.connection, REMOTE, &*self.session, REMOTE_SESSION).await?;
        let fd: zbus::zvariant::OwnedFd = input
            .call("ConnectToEIS", &(HashMap::<&str, Value>::new(),))
            .await?;
        Seat::open(fd.into(), &self.mapping).await
    }

    pub async fn stop(self) -> Result<()> {
        let remote = Proxy::new(&self.connection, REMOTE, &*self.session, REMOTE_SESSION).await?;
        remote.call::<_, _, ()>("Stop", &()).await?;
        Ok(())
    }
}
