//! The platform is chosen by the installed agent, never by a browser request.
#[cfg(target_os = "linux")]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum WaylandOutput {
    Primary,
    Virtual1440p,
    PhysicalOrVirtual,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Backend {
    #[cfg(target_os = "linux")]
    Wayland(WaylandOutput),
    #[cfg(target_os = "linux")]
    X11,
    #[cfg(windows)]
    Windows,
}

impl Backend {
    pub fn detect(lab: bool) -> Result<Self, &'static str> {
        let configured = std::env::var("SCREEN_CONTROL_NEXT_BACKEND").ok();
        #[cfg(target_os = "linux")]
        {
            let session = std::env::var("XDG_SESSION_TYPE").ok();
            match configured.as_deref().or(session.as_deref()) {
                Some("wayland-auto") => Ok(Self::Wayland(WaylandOutput::PhysicalOrVirtual)),
                _ if lab => Ok(Self::Wayland(WaylandOutput::Primary)),
                Some("x11") => Ok(Self::X11),
                Some("wayland") | None => Ok(Self::Wayland(WaylandOutput::Primary)),
                Some("wayland-virtual-1440p") => Ok(Self::Wayland(WaylandOutput::Virtual1440p)),
                _ => Err("请选择当前图形会话支持的 x11 或 wayland 后端"),
            }
        }
        #[cfg(windows)]
        {
            let _ = lab;
            match configured.as_deref() {
                Some("windows") | None => Ok(Self::Windows),
                _ => Err("Windows 主机需要 windows 桌面后端"),
            }
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            #[cfg(target_os = "linux")]
            Self::Wayland(WaylandOutput::Primary) => "GNOME Wayland",
            #[cfg(target_os = "linux")]
            Self::Wayland(WaylandOutput::Virtual1440p) => "GNOME Wayland · 2560 × 1440 虚拟屏",
            #[cfg(target_os = "linux")]
            Self::Wayland(WaylandOutput::PhysicalOrVirtual) => "GNOME Wayland · 自动选屏",
            #[cfg(target_os = "linux")]
            Self::X11 => "Linux X11",
            #[cfg(windows)]
            Self::Windows => "Windows",
        }
    }
}
