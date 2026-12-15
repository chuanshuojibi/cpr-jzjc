use gateway_plugin_sdk::{Manifest, PROTOCOL_VERSION};
use semver::Version;

#[test]
fn host_manifest_accepts_declared_host_line() {
    let manifest = Manifest::from_author_slice(include_bytes!("../../plugin.json")).unwrap();
    assert_eq!(PROTOCOL_VERSION, 7);
    assert_eq!(manifest.manifest_version, 2);
    let requirement = manifest.engines.codex_proxy_rs;
    // Derive the declared host line from the engines lower bound so this
    // test stays valid when the fork re-targets another stable host
    // release (e.g. upstream targets 3.66-rc while the fork ships 3.65).
    let text = requirement.to_string();
    let lower = text
        .split(',')
        .find_map(|part| part.trim().strip_prefix(">="))
        .expect("engines range has a >= lower bound");
    let base = Version::parse(lower.trim()).unwrap();
    let (major, minor) = (base.major, base.minor);
    for supported in [
        format!("{major}.{minor}.0-rc.0"),
        format!("{major}.{minor}.0-rc.1"),
        format!("{major}.{minor}.0"),
        format!("{major}.{minor}.0+build.1"),
    ] {
        assert!(
            requirement.matches(&Version::parse(&supported).unwrap()),
            "{supported} should match {text}"
        );
    }
    for unsupported in [
        format!("{major}.{}.0", minor - 1),
        format!("{major}.{}.0", minor + 1),
    ] {
        assert!(
            !requirement.matches(&Version::parse(&unsupported).unwrap()),
            "{unsupported} should not match {text}"
        );
    }
}
