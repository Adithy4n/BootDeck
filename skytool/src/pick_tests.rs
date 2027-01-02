//! Unit tests for pick-init. Run with: cargo test
use super::*;

/// pick-init: the build ID of a Qualcomm based ROM names the Android build second.
#[test]
fn init_for_a_double_build_id() {
    let post = "POCO/sky_global/sky:17/CQ2A.260820.002-CP2A.260605.016/1795880351:user/release-keys";
    assert_eq!(post_build_id(post), Some("CQ2A.260820.002-CP2A.260605.016"));
    let tag = |id| init_for_id(id).map(|i| i.0);
    assert_eq!(tag("CQ2A.260820.002-CP2A.260605.016"), Some("android-17.0.0_r1"));
    assert_eq!(tag("CP2A.260605.016"), Some("android-17.0.0_r1"));
    assert_eq!(tag("CP4A.260605.016-CP2A.260605.016"), Some("android-17.0.0_r2"));
    for id in ["CQ2A.260820.002", "CQ2A.260820.002-", "CQ2A.260820.002-XP9A.1", "CQ2A.260820.002-CP2A", "eng.CP2A.260605.016", ""] {
        assert_eq!(tag(id), None, "{id}");
    }
}
