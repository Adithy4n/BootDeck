//! clean-log: a log without what identifies the phone or its owner. Used for every log the app saves or shares.
use anyhow::{Context, Result};
use regex::bytes::{Captures, Regex};
use std::{borrow::Cow, fs, io::{BufRead, BufReader, Write}, process::Command};

/// Properties whose values are masked wherever they turn up, also without their name.
const SECRET_PROPS: [&str; 4] = ["ro.serialno", "ro.boot.serialno", "ro.boot.cpuid", "ro.ril.oem.psno"];

struct Cleaner {
    rules: Vec<(Regex, &'static str)>,
    digits: Regex,
    secrets: Vec<Vec<u8>>,
}

/// The check digit of an IMEI.
fn luhn(d: &[u8]) -> bool {
    d.iter().rev().enumerate().map(|(i, b)| {
        let n = u32::from(b - b'0') << (i % 2);
        n / 10 + n % 10
    }).sum::<u32>() % 10 == 0
}

fn swap(line: Vec<u8>, old: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(line.len());
    let mut i = 0;
    while i < line.len() {
        if line[i..].starts_with(old) {
            out.extend_from_slice(b"***");
            i += old.len();
        } else {
            out.push(line[i]);
            i += 1;
        }
    }
    out
}

impl Cleaner {
    fn new(secrets: Vec<String>) -> Result<Cleaner> {
        let rules = [
            // NAME=value, NAME: value, [NAME]: [value], "NAME" = "value"
            (r#"(?i-u)((?:serial_?no|serial_?number|cpuid|imei[0-9]*|meid[0-9]*|imsi[0-9]*|iccid[0-9]*|msisdn|android_?id|advertising_?id|wifimac|btmac|bdaddr|mac_?addr(?:ess)?|b?ssid|psk|passw(?:or)?d|(?:auth|access|refresh|id)_?token|ro\.ril\.oem\.psno)\]?"?[ \t]*[=:][ \t]*[\["]*)[^\s"\],;]+"#, "$1***"),
            (r"(?i-u)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", "**:**:**:**:**:**"),
            (r"(?i-u)\b[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b", "***@***"),
            (r"(?i-u)\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", "***-uuid-***"),
            (r"(?-u)\b(?:10|172|192)(?:\.[0-9]{1,3}){3}\b", "*.*.*.*"),
        ];
        Ok(Cleaner {
            rules: rules.into_iter().map(|(r, to)| Ok((Regex::new(r)?, to))).collect::<Result<_>>()?,
            digits: Regex::new(r"(?-u)\b[0-9]{15}\b")?,
            // a short value would also hit ordinary words
            secrets: secrets.into_iter().filter(|s| s.len() >= 6 && s != "unknown").map(String::into_bytes).collect(),
        })
    }

    fn line(&self, line: &[u8]) -> Vec<u8> {
        let mut out = line.to_vec();
        for s in &self.secrets {
            out = swap(out, s);
        }
        for (rule, to) in &self.rules {
            if let Cow::Owned(new) = rule.replace_all(&out, to.as_bytes()) {
                out = new;
            }
        }
        self.digits.replace_all(&out, |c: &Captures| if luhn(&c[0]) { b"***".to_vec() } else { c[0].to_vec() }).into_owned()
    }
}

pub fn run(file: &str) -> Result<()> {
    let prop = |name: &str| Command::new("getprop").arg(name).output()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string()).unwrap_or_default();
    let cleaner = Cleaner::new(SECRET_PROPS.iter().map(|p| prop(p)).collect())?;
    let mut input = BufReader::new(fs::File::open(file).with_context(|| file.to_string())?);
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    let mut line = Vec::new();
    while input.read_until(b'\n', &mut line)? > 0 {
        out.write_all(&cleaner.line(&line))?;
        line.clear();
    }
    Ok(out.flush()?)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn masks() {
        let c = Cleaner::new(vec!["ab12cd34".into(), "x".into()]).unwrap();
        let t = |s: &str| String::from_utf8(c.line(s.as_bytes())).unwrap();
        for (from, to) in [
            ("androidboot.serialno = \"1a2b3c\" a=1\n", "androidboot.serialno = \"***\" a=1\n"),
            ("x androidboot.cpuid=0xdead next", "x androidboot.cpuid=*** next"),
            ("[ro.boot.serialno]: [q1w2e3]", "[ro.boot.serialno]: [***]"),
            ("gadget says ab12cd34!", "gadget says ***!"),
            ("wlan0 a0:B1:c2:d3:e4:f5 up", "wlan0 **:**:**:**:**:** up"),
            ("account me.you@mail.example.com ok", "account ***@*** ok"),
            ("id 490154203237518.", "id ***."),
            ("filesystem e4e0b9e6-5f14-454e-ab58-2120b97c5370 r/w", "filesystem ***-uuid-*** r/w"),
            ("dhcp 192.168.1.7 ok", "dhcp *.*.*.* ok"),
            ("IMEI1: 12345, SSID=\"Home\"", "IMEI1: ***, SSID=\"***\""),
        ] {
            assert_eq!(t(from), to);
        }
        // what a boot log is for stays
        for same in ["6,0,0,-,caller=T0;Booting Linux on physical CPU 0x0000000000 [0x412fd050]",
            "androidboot.serialconsole = \"0\"", "max_idle_ns: 440795202767 ns", "id 490154203237519",
            "mem 0x0000000080000000-0x00000000808f4fff", "Linux version 6.6.166-4k", "sky: step 10 device setup done"] {
            assert_eq!(t(same), same);
        }
        assert_eq!(c.line(b"\xff\xfe imei=1\n"), b"\xff\xfe imei=***\n");
    }
}
