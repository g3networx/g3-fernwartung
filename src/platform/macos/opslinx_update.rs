use super::{
    attach_dmg, is_installed_daemon, quit_gui, read_bundle_plist_value, update_me_from_source_at,
    update_temp::create_update_temp_dmg_file, verified_dmg_update_source, verify_stored_dmg,
    VerifiedDmg,
};
use hbb_common::{anyhow::anyhow, bail, ResultType};
use serde::{Deserialize, Serialize};
use std::{
    io::{self, Read, Write},
    path::{Path, PathBuf},
    process::Command,
    sync::Mutex,
    time::Duration,
};

const BUNDLE_ID: &str = "de.g3networx.fernwartung";
const UPDATE_BASE: &str = match option_env!("OPSLINX_MACOS_UPDATE_BASE") {
    Some(base) => base,
    None => "https://linx.g3nx.net/client/platform",
};
const MAX_DMG_BYTES: u64 = 150_000_000;
static INSTALL: Mutex<()> = Mutex::new(());

#[derive(Deserialize, Serialize)]
struct Release {
    version: String,
    size: u64,
    sha256: String,
}

pub(crate) fn check() -> ResultType<Option<String>> {
    let app = installed_app()?;
    developer_id(&app)?;
    Ok(newer_release(&app)?.map(|release| release.version))
}

pub(crate) fn install(expected_version: &str) -> ResultType<()> {
    let _guard = INSTALL
        .try_lock()
        .map_err(|_| anyhow!("Ein macOS-Update läuft bereits."))?;
    require_idle()?;
    let app = installed_app()?;
    let team = developer_id(&app)?;
    let release =
        newer_release(&app)?.ok_or_else(|| anyhow!("Kein neueres macOS-Update verfügbar."))?;
    if release.version != expected_version {
        bail!("Das verfügbare Update hat sich geändert. Bitte erneut prüfen.");
    }
    let (file, path) = create_update_temp_dmg_file()?;
    let mut dmg = VerifiedDmg {
        file,
        path,
        expected_sha256: release.sha256,
    };
    let response = client()?.get(platform_url()).send()?;
    if response.status() != reqwest::StatusCode::OK {
        bail!(
            "Das macOS-Paket konnte nicht geladen werden (HTTP {}).",
            response.status()
        );
    }
    let mut download = response.take(release.size + 1);
    if io::copy(&mut download, &mut dmg.file)? != release.size {
        bail!("Die Größe des heruntergeladenen macOS-Pakets stimmt nicht.");
    }
    dmg.file.flush()?;
    verify_stored_dmg(&dmg)?;
    let path = dmg
        .path
        .to_str()
        .ok_or_else(|| anyhow!("Ungültiger Pfad für das macOS-Paket."))?;
    {
        let mount = attach_dmg(path)?;
        let candidate =
            Path::new(mount.mount_point()).join(format!("{}.app", crate::get_app_name()));
        verify_identity(&candidate, &team, None)?;
        verify_identity(&candidate, &team, Some(&designated_requirement(&app)?))?;
        verify_identity(&app, &team, Some(&designated_requirement(&candidate)?))?;
        if read_bundle_plist_value(&candidate, "G3BuildVersion")? != release.version
            || read_bundle_plist_value(&candidate, "CFBundleVersion")?
                != release.version.rsplit('.').next().unwrap_or_default()
        {
            bail!("Die installierbare App meldet eine andere Buildnummer als der Update-Feed.");
        }
        if !Command::new("/usr/sbin/spctl")
            .args(["--assess", "--type", "execute"])
            .arg(&candidate)
            .output()?
            .status
            .success()
        {
            bail!("Gatekeeper hat das macOS-Update nicht bestätigt.");
        }
    }
    let app_path = app
        .to_str()
        .ok_or_else(|| anyhow!("Ungültiger Installationspfad."))?;
    require_idle()?;
    // The existing privileged installer copies the DMG to root-owned storage
    // and checks this same SHA-256 before replacing the bundle.
    update_me_from_source_at(verified_dmg_update_source(&dmg)?, app_path)?;
    drop(dmg);
    quit_gui();
    Ok(())
}

fn require_idle() -> ResultType<()> {
    if !crate::updater::has_no_active_conns()
        || (is_installed_daemon(false) && !crate::updater::has_no_active_conns_ipc())
    {
        bail!("Das macOS-Update wartet auf das Ende der Fernwartung.");
    }
    Ok(())
}

fn installed_app() -> ResultType<PathBuf> {
    let exe = std::env::current_exe()?.canonicalize()?;
    let app = exe
        .ancestors()
        .nth(3)
        .ok_or_else(|| anyhow!("OpsLinX-App-Paket nicht gefunden."))?;
    if app.parent() != Some(Path::new("/Applications"))
        || app.extension().and_then(|suffix| suffix.to_str()) != Some("app")
        || read_bundle_plist_value(app, "CFBundleIdentifier")? != BUNDLE_ID
    {
        bail!("Installiere g3 OpsLinX im Ordner Programme, um Updates direkt aus der App zu installieren.");
    }
    Ok(app.to_owned())
}

fn developer_id(app: &Path) -> ResultType<String> {
    let output = Command::new("/usr/bin/codesign")
        .args(["-dv", "--verbose=4"])
        .arg(app)
        .output()?;
    let info = String::from_utf8_lossy(&output.stderr);
    let team = info
        .lines()
        .find_map(|line| line.strip_prefix("TeamIdentifier="))
        .unwrap_or_default();
    if !output.status.success()
        || team.len() != 10
        || !team
            .bytes()
            .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit())
    {
        bail!("Dieser Vorschau-Build braucht einmalig eine manuelle Migration auf die Developer-ID-Version.");
    }
    verify_identity(app, team, None)?;
    Ok(team.to_owned())
}

fn verify_identity(app: &Path, team: &str, previous_requirement: Option<&str>) -> ResultType<()> {
    let requirement = format!("identifier \"{BUNDLE_ID}\" and anchor apple generic and certificate leaf[subject.OU] = \"{team}\" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists");
    let output = Command::new("/usr/bin/codesign")
        .args(["--verify", "--strict", "--deep"])
        .arg(format!(
            "-R={}",
            previous_requirement.unwrap_or(&requirement)
        ))
        .arg(app)
        .output()?;
    if !output.status.success() {
        bail!("Die macOS-Signatur oder die bisherige App-Identität stimmt nicht überein.");
    }
    Ok(())
}

fn designated_requirement(app: &Path) -> ResultType<String> {
    let output = Command::new("/usr/bin/codesign")
        .args(["-d", "-r-"])
        .arg(app)
        .output()?;
    if output.status.success() {
        for bytes in [&output.stdout, &output.stderr] {
            let text = String::from_utf8_lossy(bytes);
            if let Some(value) = text
                .lines()
                .find_map(|line| line.strip_prefix("designated => "))
            {
                return Ok(value.to_owned());
            }
        }
    }
    bail!("Die App-Signatur enthält keine dauerhafte Code-Identität.");
}

fn client() -> ResultType<reqwest::blocking::Client> {
    Ok(reqwest::blocking::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .https_only(true)
        .connect_timeout(Duration::from_secs(10))
        .timeout(Duration::from_secs(180))
        .build()?)
}

fn platform_url() -> String {
    let platform = if cfg!(target_arch = "aarch64") {
        "macos_arm64"
    } else {
        "macos_intel"
    };
    format!("{UPDATE_BASE}/{platform}")
}

fn newer_release(app: &Path) -> ResultType<Option<Release>> {
    let current = read_bundle_plist_value(app, "G3BuildVersion")?;
    let current = version_parts(&current)
        .ok_or_else(|| anyhow!("Ungültige installierte OpsLinX-Version."))?;
    let response = client()?
        .get(format!("{}/update.json", platform_url()))
        .send()?;
    if response.status() == reqwest::StatusCode::NOT_FOUND {
        return Ok(None);
    }
    let mut manifest = Vec::new();
    if response.status() != reqwest::StatusCode::OK {
        bail!(
            "Der macOS-Update-Feed ist nicht erreichbar (HTTP {}).",
            response.status()
        );
    }
    response.take(4097).read_to_end(&mut manifest)?;
    if manifest.len() > 4096 {
        bail!("Der macOS-Update-Feed ist zu groß.");
    }
    let release: Release = serde_json::from_slice(&manifest)?;
    let version = version_parts(&release.version)
        .ok_or_else(|| anyhow!("Ungültige Buildnummer im macOS-Update-Feed."))?;
    if release.size == 0
        || release.size > MAX_DMG_BYTES
        || release.sha256.len() != 64
        || !release
            .sha256
            .bytes()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
    {
        bail!("Ungültige Paketdaten im macOS-Update-Feed.");
    }
    Ok((version > current).then_some(release))
}

fn version_parts(value: &str) -> Option<[u32; 5]> {
    let (core, brand) = value.split_once("-g3.")?;
    let mut core = core.split('.');
    let mut brand = brand.split('.');
    fn number(part: &str) -> Option<u32> {
        if part.is_empty() || !part.bytes().all(|c| c.is_ascii_digit()) {
            return None;
        }
        part.parse().ok()
    }
    let parts = [
        number(core.next()?)?,
        number(core.next()?)?,
        number(core.next()?)?,
        number(brand.next()?)?,
        number(brand.next()?)?,
    ];
    if core.next().is_some() || brand.next().is_some() {
        return None;
    }
    Some(parts)
}

#[cfg(test)]
mod tests {
    use super::version_parts;

    #[test]
    fn compares_real_build_numbers() {
        assert!(version_parts("1.5.3-g3.62.20063") > version_parts("1.5.3-g3.62.20062"));
        assert_eq!(version_parts("1.5.3-g3.62.20062.extra"), None);
        assert_eq!(version_parts("1.5.3-g3.62.+20062"), None);
    }
}
