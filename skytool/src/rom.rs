//! Which dualbooted ROM a command works on, and its entry in boot.cfg.
//! SKY_ROM is the entry's name (default "rom"). The loader passes it to the patched init, which takes the images from
//! /data/gsi/test/NAME. The loader takes 8 entries (CFG_MAX in loader/cfg.h), one of them the main ROM.
use anyhow::{Context, Result, bail, ensure};
use std::{env, fs, io::Write};

const MAX: usize = 8;
/// The loader's menu has room for this many letters.
const TITLE_MAX: usize = 24;
/// Stands above menu settings made in the app: a reflash keeps them.
const BY_HAND: &str = "# set in the app, kept by Flash ROM";
/// Seconds the menu may wait.
const WAIT_MAX: u32 = 60;

pub fn name() -> String {
    env::var("SKY_ROM").ok().filter(|v| !v.is_empty()).unwrap_or_else(|| "rom".into())
}

/// The ROM's folder in /roms on cust. The first ROM keeps the folder it always had.
pub fn folder(name: &str) -> &str {
    if name == "rom" { "test1" } else { name }
}

pub fn dir() -> String {
    format!("/roms/{}", folder(&name()))
}

/// tools/rom.sh has the same rule; the patched init takes 1 to 32 of these letters.
pub fn check_name(name: &str) -> Result<()> {
    ensure!((1..=32).contains(&name.len()) && name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
        && name != "main" && name != "test1", "bad ROM name: {name} (a-z, 0-9 and _, not main or test1)");
    Ok(())
}

/// A title as boot.cfg holds it: one word, _ for a space.
fn title_word(title: &str) -> Result<String> {
    let t = title.split_whitespace().collect::<Vec<_>>().join("_");
    ensure!((1..=TITLE_MAX).contains(&t.len()) && t.bytes().all(|b| b.is_ascii_alphanumeric() || b"._+-".contains(&b)),
        "bad title: {title} (up to {TITLE_MAX} letters, digits, spaces and . _ + -)");
    Ok(t)
}

struct Cfg {
    /// what stands before the first entry: menu, default, timeout
    head: String,
    /// name and text, from the entry line to the next one
    entries: Vec<(String, String)>,
}

impl Cfg {
    fn parse(text: &str) -> Result<Cfg> {
        let mut c = Cfg { head: String::new(), entries: Vec::new() };
        for line in text.lines() {
            let f: Vec<&str> = line.split_whitespace().collect();
            if f.first() == Some(&"entry") {
                let n = f.get(1).context("boot.cfg has an entry without a name")?;
                ensure!(c.find(n).is_none(), "boot.cfg has two entries {n}");
                c.entries.push((n.to_string(), String::new()));
            }
            let to = c.entries.last_mut().map_or(&mut c.head, |e| &mut e.1);
            to.push_str(line);
            to.push('\n');
        }
        ensure!(c.find("main").is_some(), "boot.cfg has no entry main");
        Ok(c)
    }

    fn find(&self, name: &str) -> Option<usize> {
        self.entries.iter().position(|e| e.0 == name)
    }

    fn roms(&self) -> impl Iterator<Item = &(String, String)> {
        self.entries.iter().filter(|e| e.0 != "main")
    }

    fn text(&self) -> String {
        self.head.clone() + &self.entries.iter().map(|e| e.1.as_str()).collect::<String>()
    }
}

fn title(entry: &str) -> Option<&str> {
    entry.lines().find_map(|l| l.trim().strip_prefix("image_set")).map(str::trim)
}

fn set_title(entry: &str, word: &str) -> String {
    entry.lines().map(|l| {
        if l.split_whitespace().next() == Some("image_set") { format!("  image_set    {word}\n") } else { format!("{l}\n") }
    }).collect()
}

/// The template (main and rom) for the ROM `name`.
fn new(template: &str, name: &str, title: &str) -> Result<String> {
    let mut c = Cfg::parse(template)?;
    let i = c.find("rom").context("the template has no entry rom")?;
    ensure!(c.entries.len() == 2, "the template must hold main and rom only");
    let text = c.entries[i].1.replacen("entry rom", &format!("entry {name}"), 1)
        .replace("/roms/test1/", &format!("/roms/{}/", folder(name)));
    c.entries[i] = (name.into(), set_title(&text, &title_word(title)?));
    Ok(c.text())
}

/// `old` with the entry `name` taken from `set`. An entry that was there keeps its title.
fn put(old: &str, set: &str, name: &str) -> Result<String> {
    let (mut old, mut set) = (Cfg::parse(old)?, Cfg::parse(set)?);
    let from = set.find(name).with_context(|| format!("the new boot.cfg has no entry {name}"))?;
    if let Some(t) = old.find(name).and_then(|i| title(&old.entries[i].1)) {
        set.entries[from].1 = set_title(&set.entries[from].1, t);
    }
    // the only ROM: its settings (menu, default, timeout) count too
    if old.roms().all(|e| e.0 == name) {
        if old.head.contains(BY_HAND) {
            set.head = old.head;
        }
        return Ok(set.text());
    }
    let entry = set.entries.swap_remove(from);
    match old.find(name) {
        Some(i) => old.entries[i] = entry,
        None => old.entries.push(entry),
    }
    ensure!(old.entries.len() <= MAX, "the loader takes {} ROMs besides the main one: erase one first", MAX - 1);
    Ok(old.text())
}

/// `old` without the entry `name`. If it was the default, the main ROM is now.
fn remove(old: &str, name: &str) -> Result<String> {
    let mut c = Cfg::parse(old)?;
    c.entries.retain(|e| e.0 != name);
    c.head = c.head.lines().map(|l| {
        if l.split_whitespace().take(2).eq(["default", name]) { "default main\n".into() } else { format!("{l}\n") }
    }).collect();
    Ok(c.text())
}

fn rename(old: &str, name: &str, title: &str) -> Result<String> {
    let mut c = Cfg::parse(old)?;
    let i = c.find(name).with_context(|| format!("boot.cfg has no entry {name}"))?;
    c.entries[i].1 = set_title(&c.entries[i].1, &title_word(title)?);
    Ok(c.text())
}

/// A setting before the first entry.
fn setting<'a>(c: &'a Cfg, key: &str) -> Option<&'a str> {
    c.head.lines().find_map(|l| {
        let mut f = l.split_whitespace();
        (f.next() == Some(key)).then(|| f.next()).flatten()
    })
}

/// How long the menu waits (0 = for a button) and what it starts then.
fn set_menu(old: &str, wait: &str, def: &str) -> Result<String> {
    let mut c = Cfg::parse(old)?;
    let wait: u32 = wait.parse().ok().filter(|w| *w <= WAIT_MAX).with_context(|| format!("bad time: {wait} (0 to {WAIT_MAX} s)"))?;
    ensure!(c.find(def).is_some(), "boot.cfg has no entry {def}");
    c.head = c.head.lines()
        .filter(|l| *l != BY_HAND && !matches!(l.split_whitespace().next(), Some("menu" | "default" | "timeout")))
        .map(|l| format!("{l}\n")).collect();
    c.head.push_str(&format!("{BY_HAND}\nmenu ask\ndefault {def}\ntimeout {wait}\n"));
    Ok(c.text())
}

/// The text of this ROM's entry.
pub fn entry(cfg: &str) -> Result<String> {
    let (mut c, name) = (Cfg::parse(cfg)?, name());
    let i = c.find(&name).with_context(|| format!("boot.cfg has no entry {name}"))?;
    Ok(c.entries.swap_remove(i).1)
}

pub fn run(args: &[&str]) -> Result<()> {
    let name = name();
    let text = |p: &str| fs::read_to_string(p).with_context(|| p.to_string());
    let (out, data) = match args {
        // NAME TITLE, one line for each ROM
        ["list", cfg] => {
            for (n, e) in Cfg::parse(&text(cfg)?)?.roms() {
                println!("{n} {}", title(e).unwrap_or(n));
            }
            return Ok(());
        }
        // SECONDS DEFAULT
        ["menu", cfg] => {
            let c = Cfg::parse(&text(cfg)?)?;
            let wait = if setting(&c, "menu") == Some("direct") { "3" } else { setting(&c, "timeout").unwrap_or("0") };
            println!("{wait} {}", setting(&c, "default").unwrap_or("main"));
            return Ok(());
        }
        ["menu", old, wait, def, out] => (out, set_menu(&text(old)?, wait, def)?),
        ["new", template, title, out] => (out, new(&text(template)?, &name, title)?),
        ["put", old, set, out] => (out, put(&text(old)?, &text(set)?, &name)?),
        ["remove", old, out] => (out, remove(&text(old)?, &name)?),
        ["rename", old, title, out] => (out, rename(&text(old)?, &name, title)?),
        _ => bail!("usage: cfg list CFG | menu CFG [SECONDS DEFAULT OUT] | new TEMPLATE TITLE OUT | put CFG NEW OUT | remove CFG OUT | rename CFG TITLE OUT"),
    };
    fs::File::create(out)?.write_all(data.as_bytes())?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const T: &str = include_str!("../../config/boot.cfg");

    #[test]
    fn several_roms() {
        let one = new(T, "rom", "rom").unwrap();
        let two = new(T, "lineage", "Lineage 24").unwrap();
        assert!(two.contains("entry lineage\n") && two.contains("/roms/lineage/boot.img") && !two.contains("test1/boot"));
        assert!(two.contains("image_set    Lineage_24\n"));
        let both = put(&one, &two, "lineage").unwrap().replace("default main", "default lineage");
        let names = |s: &str| Cfg::parse(s).unwrap().entries.iter().map(|e| e.0.clone()).collect::<Vec<_>>();
        assert_eq!(names(&both), ["main", "rom", "lineage"]);
        // a reflash keeps the title and the other ROM
        let again = put(&rename(&both, "lineage", "My ROM").unwrap(), &two, "lineage").unwrap();
        assert!(again.contains("image_set    My_ROM\n") && names(&again) == names(&both));
        // numbers picked by hand for one ROM are not used for another
        let marked = both.replace("entry rom\n", &format!("entry rom\n{}", crate::rom_dtb::tree_lines(b"", b"", None)))
            .replace("entry lineage\n", &format!("entry lineage\n{}", crate::rom_dtb::tree_lines(b"", b"", Some((3, 4)))));
        assert_eq!(crate::rom_dtb::by_hand_in(&marked).unwrap(), None);
        let gone = remove(&again, "lineage").unwrap();
        assert!(names(&gone) == ["main", "rom"] && gone.contains("default main\n"));
        let mut full = one;
        for i in 0..6 {
            let n = format!("r{i}");
            full = put(&full, &new(T, &n, &n).unwrap(), &n).unwrap();
        }
        assert!(put(&full, &two, "lineage").is_err());
        assert!(put("old\n", &two, "lineage").is_err());
    }

    #[test]
    fn menu_settings() {
        let one = new(T, "rom", "rom").unwrap();
        let set = set_menu(&one, "2", "rom").unwrap();
        let c = Cfg::parse(&set).unwrap();
        assert!(setting(&c, "timeout") == Some("2") && setting(&c, "default") == Some("rom") && setting(&c, "menu") == Some("ask"));
        for key in ["menu ", "default ", "timeout "] {
            assert_eq!(set.lines().filter(|l| l.starts_with(key)).count(), 1, "{key}");
        }
        // a reflash of the only ROM keeps them; without them the template counts
        assert!(put(&set, &one, "rom").unwrap().contains("timeout 2\n"));
        assert!(put(&one, &one.replace("timeout 5", "timeout 9"), "rom").unwrap().contains("timeout 9\n"));
        // twice does not pile up, and an erased default becomes the main ROM
        assert_eq!(set_menu(&set, "2", "rom").unwrap(), set);
        assert!(remove(&set, "rom").unwrap().contains("default main\n"));
        for (w, d) in [("61", "rom"), ("-1", "rom"), ("x", "rom"), ("", "rom"), ("5", "nope"), ("5", "")] {
            assert!(set_menu(&one, w, d).is_err(), "{w} {d}");
        }
    }

    #[test]
    fn names_and_titles() {
        for bad in ["", "main", "test1", "../x", "Rom", "a b", &"a".repeat(33)] {
            assert!(check_name(bad).is_err(), "{bad}");
        }
        assert!(check_name("rom").is_ok() && check_name("lineage_24").is_ok());
        for bad in ["", " ", "a#b", "a\nentry x\u{e9}", &"a".repeat(25)] {
            assert!(title_word(bad).is_err(), "{bad}");
        }
    }
}
