//! User-initiated updates. Only the signed distribution opts into a release feed.
use std::{
    sync::{
        atomic::{AtomicBool, Ordering},
        OnceLock,
    },
    time::Duration,
};
use tauri::{AppHandle, Url};
use tauri_plugin_updater::{Update, UpdaterExt};

// Pin the entire offer, including the URL and signature, until process exit.
// A second window or overlapping check cannot replace an offer awaiting consent.
static OFFER: OnceLock<Update> = OnceLock::new();
static INSTALLING: AtomicBool = AtomicBool::new(false);

fn secure(url: &Url) -> bool {
    url.scheme() == "https"
        && url.host_str().is_some()
        && url.username().is_empty()
        && url.password().is_none()
}

fn configuration<'a>(url: Option<&str>, key: Option<&'a str>) -> Result<(Url, &'a str), String> {
    let endpoint = url.unwrap_or_default().trim();
    let key = key.unwrap_or_default().trim();
    if endpoint.is_empty() || key.is_empty() {
        return Err("This build has no signed update channel. Download a newer build from the project's GitHub Releases page when available.".into());
    }
    let url = Url::parse(endpoint).map_err(|_| "This build has an invalid update feed URL.")?;
    if !secure(&url) {
        return Err("The update feed must use HTTPS without embedded credentials.".into());
    }
    Ok((url, key))
}

#[tauri::command]
pub async fn check_update(app: AppHandle) -> Result<Option<String>, String> {
    if let Some(update) = OFFER.get() {
        return Ok(Some(update.version.clone()));
    }
    let (url, key) = configuration(
        option_env!("ORCHESTRATOR_UPDATE_URL"),
        option_env!("ORCHESTRATOR_UPDATE_PUBKEY"),
    )?;
    let updater = app
        .updater_builder()
        .pubkey(key)
        .timeout(Duration::from_secs(20))
        .endpoints(vec![url])
        .and_then(|builder| builder.build())
        .map_err(|_| "Could not initialize this build's update channel.")?;
    let Some(mut update) = updater
        .check()
        .await
        .map_err(|_| "Could not read the release feed. Check your connection and try again.")?
    else {
        return Ok(None);
    };
    if !secure(&update.download_url) || update.signature.trim().is_empty() {
        return Err("The release needs an HTTPS installer and a signature.".into());
    }
    update.timeout = Some(Duration::from_secs(180));
    let pinned = OFFER.get_or_init(|| update);
    Ok(Some(pinned.version.clone()))
}

#[tauri::command]
pub async fn install_update(_app: AppHandle) -> Result<(), String> {
    let update = OFFER
        .get()
        .ok_or("Check for a new release and review its version before installing.")?;
    if INSTALLING.swap(true, Ordering::AcqRel) {
        return Err("An update is already being installed.".into());
    }
    // The plugin verifies the installer against the embedded public key and
    // requires the signed version to match the release (tauri.conf.json).
    let result = update
        .download_and_install(|_, _| {}, || {})
        .await
        .map_err(|_| format!("Could not download, verify or install version {}. Check the signed release and try again.", update.version));
    INSTALLING.store(false, Ordering::Release);
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn requires_both_channel_settings() {
        assert!(configuration(None, None).is_err());
        assert!(configuration(Some("https://example.org/latest.json"), Some(" ")).is_err());
        assert!(configuration(Some(""), Some("public")).is_err());
    }

    #[test]
    fn requires_https_without_credentials() {
        for bad in [
            "http://example.org/latest.json",
            "https://user:secret@example.org/latest.json",
            "file:///tmp/latest.json",
        ] {
            assert!(configuration(Some(bad), Some("public")).is_err());
        }
        let (endpoint, key) =
            configuration(Some("https://example.org/latest.json"), Some(" public\n")).unwrap();
        assert_eq!(endpoint.scheme(), "https");
        assert_eq!(key, "public");
    }
}
