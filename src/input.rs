use serde::{Deserialize, Serialize};

pub const VIDEO_RATES_MBPS: [u8; 3] = [10, 15, 20];

#[derive(Debug, Deserialize, Serialize)]
#[serde(tag = "type", rename_all = "lowercase", deny_unknown_fields)]
pub enum Input {
    Key {
        key: char,
    },
    Click {
        x: u16,
        y: u16,
    },
    Move {
        x: u16,
        y: u16,
    },
    Button {
        button: u8,
        down: bool,
        x: u16,
        y: u16,
    },
    Scroll {
        dx: i8,
        dy: i8,
    },
    KeyEvent {
        code: String,
        down: bool,
        #[serde(default, rename = "numLock", skip_serializing_if = "Option::is_none")]
        num_lock: Option<bool>,
    },
    Quality {
        smooth: bool,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        mbps: Option<u8>,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        automatic: bool,
    },
    Activity,
    ReleaseAll,
}

impl Input {
    pub fn counts_as_activity(&self) -> bool {
        match self {
            Self::ReleaseAll => false,
            Self::Quality { automatic, .. } => !automatic,
            _ => true,
        }
    }

    pub fn valid(&self) -> bool {
        match self {
            Self::Key { key } => keycode(*key).is_some(),
            Self::Click { x, y } | Self::Move { x, y } => *x < 800 && *y < 600,
            Self::Button { button, x, y, .. } => *button <= 4 && *x < 800 && *y < 600,
            Self::Scroll { dx, dy } => {
                (-8..=8).contains(dx) && (-8..=8).contains(dy) && (*dx != 0 || *dy != 0)
            }
            Self::KeyEvent {
                code,
                down,
                num_lock,
            } => {
                let keypad = code
                    .strip_prefix("Numpad")
                    .is_some_and(|key| key == "Decimal" || matches!(key.as_bytes(), [b'0'..=b'9']));
                physical_keycode(code).is_some() && (num_lock.is_none() || (*down && keypad))
            }
            Self::Quality {
                smooth,
                mbps,
                automatic,
            } => {
                if *smooth {
                    mbps.is_none() && !automatic
                } else {
                    mbps.is_none_or(|rate| VIDEO_RATES_MBPS.contains(&rate))
                }
            }
            Self::ReleaseAll | Self::Activity => true,
        }
    }
}

fn keycode(key: char) -> Option<u32> {
    [
        ("1234567890", 2),
        ("qwertyuiop", 16),
        ("asdfghjkl", 30),
        ("zxcvbnm", 44),
    ]
    .iter()
    .find_map(|(row, first)| row.find(key).map(|i| first + i as u32))
}

// DOM KeyboardEvent.code describes a physical key; the target owns the keyboard layout.
fn physical_keycode(code: &str) -> Option<u32> {
    let fixed = match code {
        "Escape" => 1,
        "Minus" => 12,
        "Equal" => 13,
        "Backspace" => 14,
        "Tab" => 15,
        "BracketLeft" => 26,
        "BracketRight" => 27,
        "Enter" => 28,
        "ControlLeft" => 29,
        "Semicolon" => 39,
        "Quote" => 40,
        "Backquote" => 41,
        "ShiftLeft" => 42,
        "Backslash" => 43,
        "Comma" => 51,
        "Period" => 52,
        "Slash" => 53,
        "ShiftRight" => 54,
        "AltLeft" => 56,
        "Space" => 57,
        "CapsLock" => 58,
        "F11" => 87,
        "F12" => 88,
        "ControlRight" => 97,
        "AltRight" => 100,
        "Home" => 102,
        "ArrowUp" => 103,
        "PageUp" => 104,
        "ArrowLeft" => 105,
        "ArrowRight" => 106,
        "End" => 107,
        "ArrowDown" => 108,
        "PageDown" => 109,
        "Insert" => 110,
        "Delete" => 111,
        "MetaLeft" => 125,
        "MetaRight" => 126,
        "Numpad0" => 82,
        "Numpad1" => 79,
        "Numpad2" => 80,
        "Numpad3" => 81,
        "Numpad4" => 75,
        "Numpad5" => 76,
        "Numpad6" => 77,
        "Numpad7" => 71,
        "Numpad8" => 72,
        "Numpad9" => 73,
        "NumpadMultiply" => 55,
        "NumpadSubtract" => 74,
        "NumpadAdd" => 78,
        "NumpadDecimal" => 83,
        "NumpadEnter" => 96,
        "NumpadDivide" => 98,
        "NumpadEqual" => 117,
        "NumpadComma" => 121,
        "NumLock" => 69,
        "ScrollLock" => 70,
        "IntlBackslash" => 86,
        "ContextMenu" => 127,
        "PrintScreen" => 99,
        "Pause" => 119,
        _ => match code.as_bytes() {
            [b'K', b'e', b'y', ch @ b'A'..=b'Z'] => {
                return keycode(char::from(ch.to_ascii_lowercase()));
            }
            [b'D', b'i', b'g', b'i', b't', ch @ b'0'..=b'9'] => return keycode(char::from(*ch)),
            [b'F', n @ b'1'..=b'9'] => 59 + u32::from(n - b'1'),
            [b'F', b'1', b'0'] => 68,
            [b'F', b'1', n @ b'3'..=b'9'] => 183 + u32::from(n - b'3'),
            [b'F', b'2', n @ b'0'..=b'4'] => 190 + u32::from(n - b'0'),
            _ => return None,
        },
    };
    Some(fixed)
}

#[cfg(target_os = "linux")]
pub use wayland::Seat;

#[cfg(target_os = "linux")]
mod wayland {
    use super::{Input, keycode, physical_keycode};
    use futures_util::{FutureExt, StreamExt};
    use reis::{
        ei,
        event::{Connection, Device, DeviceCapability as Cap, EiEvent},
        tokio::EiConvertEventStream,
    };
    use std::{collections::BTreeSet, os::fd::OwnedFd, os::unix::net::UnixStream};

    type Result<T> = std::result::Result<T, Box<dyn std::error::Error + Send + Sync>>;

    pub struct Seat {
        connection: Connection,
        events: EiConvertEventStream,
        keyboard: Device,
        pointer: Device,
        scroll: Device,
        region: (u32, u32, u32, u32),
        held_keys: BTreeSet<u32>,
        held_buttons: BTreeSet<u32>,
    }

    impl Seat {
        pub async fn open(fd: OwnedFd, mapping: &str) -> Result<Self> {
            let context = ei::Context::new(UnixStream::from(fd))?;
            let (connection, mut events) = context
                .handshake_tokio("screen-control-next", ei::handshake::ContextType::Sender)
                .await?;
            let mut keyboard = None;
            let mut pointer = None;
            let mut scroll = None;
            while let Some(event) = events.next().await {
                match event? {
                    EiEvent::SeatAdded(e) => e.seat.bind_capabilities(
                        Cap::Keyboard
                            | Cap::Pointer
                            | Cap::PointerAbsolute
                            | Cap::Button
                            | Cap::Scroll,
                    ),
                    EiEvent::DeviceResumed(e) => {
                        e.device.device().start_emulating(e.serial, 0);
                        if e.device.has_capability(Cap::Keyboard) {
                            keyboard = Some(e.device.clone());
                        }
                        if e.device.has_capability(Cap::Scroll) {
                            scroll = Some(e.device.clone());
                        }
                        if e.device.has_capability(Cap::PointerAbsolute)
                            && e.device.has_capability(Cap::Button)
                            && let Some(region) = e.device.regions().iter().find(|r| {
                                r.mapping_id.as_deref() == Some(mapping)
                                    && r.width > 0
                                    && r.height > 0
                            })
                        {
                            let bounds = (region.x, region.y, region.width, region.height);
                            pointer = Some((e.device, bounds));
                        }
                    }
                    EiEvent::Disconnected(_) => break,
                    _ => {}
                }
                connection.flush()?;
                if let (Some(k), Some((p, bounds)), Some(wheel)) = (&keyboard, &pointer, &scroll) {
                    return Ok(Self {
                        connection,
                        events,
                        keyboard: k.clone(),
                        pointer: p.clone(),
                        region: *bounds,
                        scroll: wheel.clone(),
                        held_keys: BTreeSet::new(),
                        held_buttons: BTreeSet::new(),
                    });
                }
            }
            Err("虚拟输入设备未就绪".into())
        }

        fn frame(&self, device: &Device) {
            let now = rustix::time::clock_gettime(rustix::time::ClockId::Monotonic);
            device.device().frame(
                self.connection.serial(),
                now.tv_sec as u64 * 1_000_000 + now.tv_nsec as u64 / 1000,
            );
        }

        fn motion(&self, x: u16, y: u16) -> Result<()> {
            let pointer = self
                .pointer
                .interface::<ei::PointerAbsolute>()
                .ok_or("缺少指针")?;
            let (left, top, width, height) = self.region;
            let px = left as f32 + f32::from(x) * (width - 1) as f32 / 799.0;
            let py = top as f32 + f32::from(y) * (height - 1) as f32 / 599.0;
            pointer.motion_absolute(px, py);
            self.frame(&self.pointer);
            Ok(())
        }

        fn key(&mut self, code: u32, down: bool) -> Result<()> {
            let keyboard = self
                .keyboard
                .interface::<ei::Keyboard>()
                .ok_or("缺少键盘")?;
            if self.held_keys.contains(&code) == down {
                return Ok(());
            }
            let state = if down {
                self.held_keys.insert(code);
                ei::keyboard::KeyState::Press
            } else {
                self.held_keys.remove(&code);
                ei::keyboard::KeyState::Released
            };
            keyboard.key(code, state);
            self.frame(&self.keyboard);
            Ok(())
        }

        fn button(&mut self, code: u32, down: bool) -> Result<()> {
            let pointer = self
                .pointer
                .interface::<ei::Button>()
                .ok_or("缺少鼠标按键")?;
            if self.held_buttons.contains(&code) == down {
                return Ok(());
            }
            let state = if down {
                self.held_buttons.insert(code);
                ei::button::ButtonState::Press
            } else {
                self.held_buttons.remove(&code);
                ei::button::ButtonState::Released
            };
            pointer.button(code, state);
            self.frame(&self.pointer);
            Ok(())
        }

        fn release_all(&mut self) -> Result<()> {
            while let Some(&code) = self.held_buttons.first() {
                self.button(code, false)?;
            }
            while let Some(&code) = self.held_keys.first() {
                self.key(code, false)?;
            }
            self.connection.flush()?;
            Ok(())
        }

        pub fn send(&mut self, input: Input, toggle_num_lock: bool) -> Result<()> {
            while let Some(event) = self.events.next().now_or_never() {
                match event.ok_or("输入连接已关闭")?? {
                    EiEvent::DevicePaused(_)
                    | EiEvent::DeviceRemoved(_)
                    | EiEvent::Disconnected(_) => {
                        return Err("输入设备已暂停".into());
                    }
                    _ => (),
                }
            }
            match input {
                Input::Move { x, y } => self.motion(x, y)?,
                Input::Button { button, down, x, y } => {
                    let code = *[0x110, 0x112, 0x111, 0x113, 0x114]
                        .get(usize::from(button))
                        .ok_or("不支持的鼠标按键")?;
                    self.motion(x, y)?;
                    self.button(code, down)?;
                }
                Input::Click { x, y } => {
                    self.motion(x, y)?;
                    if !self.held_buttons.contains(&0x110) {
                        self.button(0x110, true)?;
                        self.button(0x110, false)?;
                    }
                }
                Input::Key { key } => {
                    let code = keycode(key).ok_or("不支持的键位")?;
                    if !self.held_keys.contains(&code) {
                        self.key(code, true)?;
                        self.key(code, false)?;
                    }
                }
                Input::KeyEvent { code, down, .. } => {
                    if toggle_num_lock {
                        self.key(69, true)?;
                        self.key(69, false)?;
                    }
                    self.key(physical_keycode(&code).ok_or("不支持的键位")?, down)?
                }
                Input::Scroll { dx, dy } => {
                    self.scroll
                        .interface::<ei::Scroll>()
                        .ok_or("缺少滚轮")?
                        .scroll_discrete(i32::from(dx) * 120, i32::from(dy) * 120);
                    self.frame(&self.scroll);
                }
                Input::Quality { .. } => return Err("画质命令应由媒体工作器处理".into()),
                Input::Activity => return Ok(()),
                Input::ReleaseAll => return self.release_all(),
            }
            self.connection.flush()?;
            Ok(())
        }
    }

    impl Drop for Seat {
        fn drop(&mut self) {
            let _ = self.release_all();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn network_feedback_does_not_renew_the_lease() {
        for (json, active) in [
            (r#"{"type":"quality","smooth":false,"mbps":20}"#, true),
            (r#"{"type":"quality","smooth":true}"#, true),
            (
                r#"{"type":"quality","smooth":false,"automatic":true}"#,
                false,
            ),
            (
                r#"{"type":"quality","smooth":false,"mbps":10,"automatic":true}"#,
                false,
            ),
            (r#"{"type":"releaseall"}"#, false),
            (r#"{"type":"activity"}"#, true),
        ] {
            let event: Input = serde_json::from_str(json).unwrap();
            assert!(event.valid());
            assert_eq!(event.counts_as_activity(), active);
        }
    }

    #[test]
    fn physical_keys_and_bounded_pointer_contract() {
        for (code, expected) in [
            ("KeyK", 37),
            ("Digit0", 11),
            ("ControlRight", 97),
            ("F1", 59),
            ("F10", 68),
            ("F12", 88),
            ("F13", 183),
            ("F24", 194),
            ("NumLock", 69),
            ("Numpad0", 82),
            ("NumpadEnter", 96),
            ("NumpadDivide", 98),
        ] {
            assert_eq!(physical_keycode(code), Some(expected));
        }
        for invalid in [
            "KeyA0", "Keya", "Digit10", "F01", "F25", "Numpad10", "AltGraph",
        ] {
            assert_eq!(physical_keycode(invalid), None);
        }
        for json in [
            r#"{"type":"scroll","dx":8,"dy":-8}"#,
            r#"{"type":"button","button":2,"down":false,"x":799,"y":599}"#,
            r#"{"type":"releaseall"}"#,
            r#"{"type":"quality","smooth":true}"#,
            r#"{"type":"quality","smooth":false}"#,
            r#"{"type":"quality","smooth":false,"mbps":10}"#,
            r#"{"type":"quality","smooth":false,"mbps":15}"#,
            r#"{"type":"quality","smooth":false,"mbps":20}"#,
            r#"{"type":"quality","smooth":false,"mbps":15,"automatic":true}"#,
            r#"{"type":"keyevent","code":"Numpad0","down":true,"numLock":false}"#,
            r#"{"type":"keyevent","code":"ShiftLeft","down":true}"#,
        ] {
            let event: Input = serde_json::from_str(json).unwrap();
            assert!(event.valid());
            assert_eq!(
                serde_json::to_value(event).unwrap(),
                serde_json::from_str::<serde_json::Value>(json).unwrap()
            );
        }
        for json in [
            r#"{"type":"keyevent","code":"KeyA","down":true,"numLock":true}"#,
            r#"{"type":"keyevent","code":"Numpad0","down":false,"numLock":false}"#,
            r#"{"type":"scroll","dx":9,"dy":0}"#,
            r#"{"type":"quality","smooth":true,"mbps":20}"#,
            r#"{"type":"quality","smooth":true,"automatic":true}"#,
            r#"{"type":"quality","smooth":false,"mbps":0}"#,
            r#"{"type":"quality","smooth":false,"mbps":21}"#,
            r#"{"type":"scroll","dx":0,"dy":0}"#,
            r#"{"type":"button","button":5,"down":true,"x":0,"y":0}"#,
        ] {
            assert!(!serde_json::from_str::<Input>(json).unwrap().valid());
        }
    }
}
