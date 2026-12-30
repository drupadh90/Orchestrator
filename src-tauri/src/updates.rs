//! Opt-in release lookup only. The host and path are fixed, redirects
//! are refused, and the result can never supply a download URL or command.
use std::{
    ffi::c_void,
    ptr::{null, null_mut},
};
use windows_sys::{core::w, Win32::Networking::WinHttp::*};

struct Internet(*mut c_void);
impl Internet {
    fn new(raw: *mut c_void) -> Result<Self, String> {
        check(!raw.is_null())?;
        Ok(Self(raw))
    }
}
impl Drop for Internet {
    fn drop(&mut self) {
        // SAFETY: the non-null handle has one owner and no async operations.
        unsafe {
            WinHttpCloseHandle(self.0);
        }
    }
}

fn check(ok: bool) -> Result<(), String> {
    if ok {
        Ok(())
    } else {
        Err(format!(
            "GitHub release check failed: {}",
            std::io::Error::last_os_error()
        ))
    }
}

fn parse(body: &[u8]) -> Result<String, String> {
    let release = serde_json::from_slice::<serde_json::Value>(body)
        .map_err(|_| "Invalid GitHub release response")?;
    let tag = release["tag_name"].as_str().unwrap_or("");
    let parts: Vec<_> = tag.strip_prefix('v').unwrap_or("").split('.').collect();
    if tag.len() > 40
        || parts.len() != 3
        || !parts.iter().all(|s| {
            !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()) && s.parse::<u32>().is_ok()
        })
    {
        return Err("Unsupported GitHub release tag".into());
    }
    Ok(tag.to_owned())
}

fn fetch() -> Result<String, String> {
    // SAFETY: all input strings are NUL-terminated static wide literals.
    // WinHTTP runs synchronously, the session outlives its derived handles,
    // and each output pointer has a size bounded by its provided buffer.
    unsafe {
        let session = Internet::new(WinHttpOpen(
            w!("Orchestrator"),
            WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY,
            null(),
            null(),
            0,
        ))?;
        check(WinHttpSetTimeouts(session.0, 5000, 7000, 7000, 10000) != 0)?;
        let connect = Internet::new(WinHttpConnect(session.0, w!("api.github.com"), 443, 0))?;
        let request = Internet::new(WinHttpOpenRequest(
            connect.0,
            w!("GET"),
            w!("/repos/drupadh90/Orchestrator/releases/latest"),
            null(),
            null(),
            null(),
            WINHTTP_FLAG_SECURE,
        ))?;
        let policy = WINHTTP_OPTION_REDIRECT_POLICY_NEVER;
        check(
            WinHttpSetOption(
                request.0,
                WINHTTP_OPTION_REDIRECT_POLICY,
                (&raw const policy).cast(),
                4,
            ) != 0,
        )?;
        check(WinHttpSendRequest(request.0, null(), 0, null(), 0, 0, 0) != 0)?;
        check(WinHttpReceiveResponse(request.0, null_mut()) != 0)?;
        let mut status = 0u32;
        let mut size = 4;
        check(
            WinHttpQueryHeaders(
                request.0,
                WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                null(),
                (&raw mut status).cast(),
                &mut size,
                null_mut(),
            ) != 0,
        )?;
        if status != 200 {
            return Err(format!(
                "GitHub returned HTTP {status}. Open View releases to check manually."
            ));
        }
        let mut data = Vec::new();
        let mut buf = [0u8; 8192];
        loop {
            let mut read = 0;
            check(
                WinHttpReadData(
                    request.0,
                    buf.as_mut_ptr().cast(),
                    buf.len() as u32,
                    &mut read,
                ) != 0,
            )?;
            if read == 0 {
                return parse(&data);
            }
            if data.len() + read as usize > 512 * 1024 {
                return Err("GitHub release response too large".into());
            }
            data.extend_from_slice(&buf[..read as usize]);
        }
    }
}
#[tauri::command]
pub async fn latest_version() -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(fetch)
        .await
        .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn accepts_only_numeric_release_tags() {
        assert_eq!(parse(br#"{"tag_name":"v1.2.30"}"#).unwrap(), "v1.2.30");
        for tag in ["v1.2.3/", "1.2.3", "v.1.2", "v1.2.3.4", "v1.2.3<script>"] {
            assert!(parse(serde_json::json!({"tag_name":tag}).to_string().as_bytes()).is_err());
        }
    }

    #[test]
    #[ignore = "Makes a live public GitHub request"]
    fn github_version() {
        println!("{}", fetch().unwrap());
    }
}
