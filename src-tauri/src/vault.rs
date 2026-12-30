//! Store provider credentials in Windows Credential Manager. Only the bridge
//! can retrieve the value. The webview can set, remove or check for a key.
use keyring::{Entry, Error};
use std::sync::Mutex;

const SERVICE: &str = "org.orchestrator.desktop";
// Serialize overlapping UI edits and bridge reads of the same credential.
static LOCK: Mutex<()> = Mutex::new(());

fn account(id: &str, provider: &str) -> Result<String, String> {
    if !matches!(
        provider,
        "openai"
            | "anthropic"
            | "xai"
            | "gemini"
            | "openrouter"
            | "deepseek"
            | "compatible"
            | "chatgpt-dots"
            | "grok-bot"
            | "webhook"
            | "mcp-http"
            | "jules"
            | "copilot-cloud"
            | "suparagent"
    ) {
        return Err("Choose a hosted API provider.".into());
    }
    if id.is_empty()
        || id.len() > 40
        || id.starts_with('-')
        || id.ends_with('-')
        || !id
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
    {
        return Err("Invalid model identifier.".into());
    }
    Ok(format!("{provider}:{id}"))
}

fn valid_key(key: &str) -> Result<(), String> {
    // Windows generic credentials allow a 2,560-byte blob. keyring converts
    // passwords to UTF-16. Providers expect a single printable ASCII token.
    if key.is_empty() || key.len() > 1280 || !key.bytes().all(|b| b.is_ascii_graphic()) {
        return Err("Use 1–1,280 printable ASCII characters without spaces. Windows credentials are limited to 2,560 UTF-16 bytes and provider headers require ASCII.".into());
    }
    Ok(())
}

// Never format the underlying errors. Some variants carry raw credential bytes.
fn credential_error(error: Error) -> String {
    match error {
        Error::NoEntry => "Save an API key for this model in Agents.",
        Error::NoStorageAccess(_) => "Windows Credential Manager is unavailable. Check your login.",
        Error::BadEncoding(_) => "The saved credential is unreadable. Replace its key in Agents.",
        Error::TooLong(_, _) => "This key exceeds the Windows credential size limit.",
        _ => "Windows Credential Manager could not complete this action.",
    }
    .into()
}

fn access<T>(
    id: &str,
    provider: &str,
    operation: impl FnOnce(&Entry) -> keyring::Result<T>,
) -> Result<T, String> {
    let user = account(id, provider)?;
    let _lock = LOCK
        .lock()
        .map_err(|_| "Restart the app to use saved keys.")?;
    let entry = Entry::new(SERVICE, &user).map_err(credential_error)?;
    operation(&entry).map_err(credential_error)
}

#[tauri::command]
pub fn store_key(id: String, provider: String, key: String) -> Result<(), String> {
    valid_key(&key)?;
    access(&id, &provider, |entry| entry.set_password(&key))
}

#[tauri::command]
pub fn has_key(id: String, provider: String) -> Result<bool, String> {
    access(&id, &provider, |entry| match entry.get_attributes() {
        Ok(_) => Ok(true),
        Err(Error::NoEntry) => Ok(false),
        Err(error) => Err(error),
    })
}

#[tauri::command]
pub fn remove_key(id: String, provider: String) -> Result<(), String> {
    access(&id, &provider, |entry| match entry.delete_credential() {
        Ok(()) | Err(Error::NoEntry) => Ok(()),
        Err(error) => Err(error),
    })
}

pub fn fetch(id: &str, provider: &str) -> Result<String, String> {
    let key = access(id, provider, Entry::get_password)?;
    valid_key(&key)?;
    Ok(key)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_model_and_provider_scope() {
        assert_ne!(
            account("review", "openai").unwrap(),
            account("review", "xai").unwrap()
        );
        assert_ne!(
            account("review", "openai").unwrap(),
            account("review-2", "openai").unwrap()
        );
        for id in ["", "a:b", "../a", "a b", "A", "-x", "x-", "x\0a"] {
            assert!(account(id, "anthropic").is_err());
        }
        for provider in ["", "unknown", "ollama", "openai:abc"] {
            assert!(account("agent", provider).is_err());
        }
    }

    #[test]
    fn rejects_invalid_secrets_without_echoing_them() {
        for bad in ["", "token\nheader", "token token", "token\0", "tøkén"] {
            assert!(valid_key(bad).is_err());
        }
        let long = "x".repeat(1281);
        assert!(!valid_key(&long).unwrap_err().contains(&long));
        let cause = Error::BadEncoding(b"secret-material".to_vec());
        assert!(!credential_error(cause).contains("secret-material"));
    }

    #[cfg(windows)]
    #[test]
    #[ignore = "Creates and removes a disposable Windows Credential Manager entry"]
    fn windows_keychain_roundtrip() -> Result<(), String> {
        use std::time::{SystemTime, UNIX_EPOCH};
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let id = format!("test-{}-{nonce}", std::process::id());
        let provider = "openai".to_string();
        assert!(!has_key(id.clone(), provider.clone())?);
        let value = format!("disposable-{nonce}");
        store_key(id.clone(), provider.clone(), value.clone())?;
        let present = has_key(id.clone(), provider.clone());
        let readback = fetch(&id, &provider);
        remove_key(id.clone(), provider.clone())?;
        assert!(present?);
        assert!(readback? == value);
        assert!(!has_key(id, provider)?);
        Ok(())
    }
}
