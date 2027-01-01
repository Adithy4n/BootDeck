//! Make one domain permissive in a compiled SELinux policy. Nothing else in the policy changes.
//! Layout: policydb.c in the kernel and libsepol. Only what stands before the type names is read.
use anyhow::{Context, Result, ensure};

struct Reader<'a> {
    d: &'a [u8],
    at: usize,
}

impl<'a> Reader<'a> {
    fn take(&mut self, n: usize) -> Result<&'a [u8]> {
        let end = self.at.checked_add(n).context("the policy is damaged")?;
        let out = self.d.get(self.at..end).context("the policy is cut short")?;
        self.at = end;
        Ok(out)
    }

    fn word(&mut self) -> Result<u32> {
        Ok(u32::from_le_bytes(self.take(4)?.try_into()?))
    }

    fn words<const N: usize>(&mut self) -> Result<[u32; N]> {
        let mut out = [0; N];
        for w in &mut out {
            *w = self.word()?;
        }
        Ok(out)
    }

    fn name(&mut self, len: u32) -> Result<&'a [u8]> {
        self.take(len as usize)
    }

    /// (first bit, 64 bits) for each node
    fn bitmap(&mut self) -> Result<Vec<(u32, u64)>> {
        let [unit, _high, count] = self.words()?;
        ensure!(unit == 64, "the policy has a bitmap this tool does not know");
        let mut out = Vec::new();
        for _ in 0..count {
            let start = self.word()?;
            out.push((start, u64::from_le_bytes(self.take(8)?.try_into()?)));
        }
        Ok(out)
    }

    fn constraints(&mut self, count: u32, version: u32) -> Result<()> {
        for _ in 0..count {
            let [_perms, exprs] = self.words()?;
            for _ in 0..exprs {
                let [kind, _attr, _op] = self.words()?;
                if kind == 5 {
                    // names
                    self.bitmap()?;
                    if version >= 29 {
                        self.bitmap()?;
                        self.bitmap()?;
                        self.word()?;
                    }
                }
            }
        }
        Ok(())
    }

    fn permissions(&mut self, count: u32) -> Result<()> {
        for _ in 0..count {
            let [len, _value] = self.words()?;
            self.name(len)?;
        }
        Ok(())
    }
}

fn bitmap_bytes(nodes: &[(u32, u64)]) -> Vec<u8> {
    let high = nodes.last().map_or(0, |n| n.0 + 64);
    let mut out: Vec<u8> = [64, high, nodes.len() as u32].iter().flat_map(|w| w.to_le_bytes()).collect();
    for (start, map) in nodes {
        out.extend_from_slice(&start.to_le_bytes());
        out.extend_from_slice(&map.to_le_bytes());
    }
    out
}

pub fn permissive(policy: &[u8], domain: &str) -> Result<Vec<u8>> {
    let mut r = Reader { d: policy, at: 0 };
    let [magic, len] = r.words()?;
    ensure!(magic == 0xf97c_ff8c && r.name(len)? == b"SE Linux", "not a compiled SELinux policy");
    let [version, _config, symbols, _contexts] = r.words()?;
    ensure!((26..=35).contains(&version) && symbols == 8, "SELinux policy version {version} is not known to this tool");
    r.bitmap()?; // capabilities
    let from = r.at;
    let mut nodes = r.bitmap()?;
    let to = r.at;
    if version >= 35 {
        r.bitmap()?; // types that are never audited
    }

    let [_, commons] = r.words()?;
    for _ in 0..commons {
        let [len, _value, _, perms] = r.words()?;
        r.name(len)?;
        r.permissions(perms)?;
    }
    let [_, classes] = r.words()?;
    for _ in 0..classes {
        let [len, common, _value, _, perms, rules] = r.words()?;
        r.name(len)?;
        r.name(common)?;
        r.permissions(perms)?;
        r.constraints(rules, version)?;
        let checks = r.word()?;
        r.constraints(checks, version)?;
        // default user, role and range; then type
        r.take(if version >= 28 { 16 } else if version == 27 { 12 } else { 0 })?;
    }
    let [_, roles] = r.words()?;
    for _ in 0..roles {
        let [len, _value, _bounds] = r.words()?;
        r.name(len)?;
        r.bitmap()?;
        r.bitmap()?;
    }
    let [_, types] = r.words()?;
    let mut found = None;
    for _ in 0..types {
        let [len, value, properties, _bounds] = r.words()?;
        // 2: an attribute, not a type
        if r.name(len)? == domain.as_bytes() && properties & 2 == 0 {
            found = Some(value);
        }
    }
    let value = found.with_context(|| format!("the policy has no domain {domain}"))?;

    let (start, bit) = (value / 64 * 64, 1u64 << (value % 64));
    match nodes.binary_search_by_key(&start, |n| n.0) {
        Ok(i) => nodes[i].1 |= bit,
        Err(i) => nodes.insert(i, (start, bit)),
    }
    Ok([&policy[..from], &bitmap_bytes(&nodes), &policy[to..]].concat())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A policy's start: two types and an attribute, then bytes that must stay.
    fn policy(version: u32, permissive: &[(u32, u64)]) -> Vec<u8> {
        let w = |v: &[u32]| v.iter().flat_map(|x| x.to_le_bytes()).collect::<Vec<u8>>();
        let mut p = [w(&[0xf97c_ff8c, 8]), b"SE Linux".to_vec(), w(&[version, 1, 8, 9])].concat();
        p.extend(bitmap_bytes(&[(0, 5)]));
        p.extend(bitmap_bytes(permissive));
        if version >= 35 {
            p.extend(bitmap_bytes(&[(64, 1)]));
        }
        p.extend([w(&[1, 1, 4, 1, 1, 1]), b"file".to_vec(), w(&[4, 1]), b"read".to_vec()].concat());
        let set = bitmap_bytes(&[(0, 2)]);
        p.extend([w(&[1, 1, 4, 4, 1, 1, 1, 1]), b"lnk_file".to_vec(), w(&[4, 1]), b"open".to_vec()].concat());
        p.extend([w(&[1, 2, 4, 1, 1, 5, 1, 1]), set.clone()].concat());
        if version >= 29 {
            p.extend([set.clone(), set.clone(), w(&[0])].concat());
        }
        p.extend(w(&[0]));
        p.extend(vec![0; if version >= 28 { 16 } else { 12 }]);
        p.extend([w(&[1, 1, 1, 1, 0]), b"r".to_vec(), set.clone(), set].concat());
        p.extend([w(&[130, 3, 4, 7, 1, 0]), b"init".to_vec(), w(&[6, 130, 1, 0]), b"kernel".to_vec(), w(&[6, 9, 2, 0]), b"domain".to_vec()].concat());
        p.extend(b"the rest");
        p
    }

    #[test]
    fn one_domain() {
        for version in [27, 30, 33, 35] {
            let old = policy(version, &[]);
            assert_eq!(permissive(&old, "kernel").unwrap(), policy(version, &[(128, 4)]));
            assert_eq!(permissive(&old, "init").unwrap(), policy(version, &[(0, 128)]));
            // one that is there stays, and twice is the same as once
            let both = policy(version, &[(0, 128), (128, 4)]);
            assert_eq!(permissive(&policy(version, &[(0, 128)]), "kernel").unwrap(), both);
            assert_eq!(permissive(&both, "kernel").unwrap(), both);
            for name in ["domain", "nope", ""] {
                assert!(permissive(&old, name).is_err(), "{name}");
            }
        }
    }

    /// A whole policy of a phone: SKY_POLICY=FILE SKY_DOMAIN=NAME cargo test real_policy -- --ignored, then compare FILE and FILE.new with seinfo.
    #[test]
    #[ignore = "needs a policy file"]
    fn real_policy() {
        let path = std::env::var("SKY_POLICY").unwrap();
        let name = std::env::var("SKY_DOMAIN").unwrap();
        let old = std::fs::read(&path).unwrap();
        let new = permissive(&old, &name).unwrap();
        assert_eq!(permissive(&new, &name).unwrap(), new);
        std::fs::write(format!("{path}.new"), new).unwrap();
    }

    #[test]
    fn damaged() {
        let p = policy(30, &[]);
        for n in 0..p.len() - 8 {
            assert!(permissive(&p[..n], "kernel").is_err(), "{n}");
        }
        assert!(permissive(b"junk", "kernel").is_err() && permissive(&policy(99, &[]), "kernel").is_err());
    }
}
