pub mod extractor;
pub mod metadata;
pub mod simd;
mod aera;
mod aera_direct;

use crate::cmd::extractor::Extractor;
use anyhow::Result;
use clap::{Parser, ValueHint};
use std::path::PathBuf;

#[derive(Debug, Parser)]
#[clap(
    about,
    author,
    propagate_version = true,
    version = env!("CARGO_PKG_VERSION"),
)]
pub struct Cmd {
    /// Recovery integration: exact empty output directory and machine progress.
    #[clap(long, hide = true, requires = "strict",
           requires = "output_dir", requires = "partitions", conflicts_with = "list",
           conflicts_with = "no_verify")]
    pub(super) aera: bool,
    /// Internal AERA write phase. One claimed block fd per selected partition, in order.
    #[clap(long, hide = true, requires = "aera", requires = "aera_manifest")]
    pub(super) aera_block_fd: Vec<i32>,
    #[clap(long, hide = true, requires = "aera_block_fd")]
    pub(super) aera_manifest: Option<String>,
    /// List partitions instead of extracting them
    #[clap(
        conflicts_with = "threads",
        conflicts_with = "output_dir",
        conflicts_with = "partitions",
        conflicts_with = "no_verify",
        long,
        short
    )]
    pub(super) list: bool,

    /// Number of threads to use during extraction
    #[clap(long, short, value_name = "NUMBER")]
    pub(super) threads: Option<usize>,

    /// Set output directory
    #[clap(long, short, value_hint = ValueHint::DirPath, value_name = "PATH")]
    pub(super) output_dir: Option<PathBuf>,

    /// Dump only selected partitions (comma-separated)
    #[clap(short = 'p', long, value_delimiter = ',', value_name = "PARTITIONS")]
    pub(super) partitions: Vec<String>,

    /// Skip file verification (dangerous!)
    #[clap(long, conflicts_with = "strict")]
    pub(super) no_verify: bool,

    /// Require cryptographic hashes and enforce verification; fails if any required hash is missing
    #[clap(
        long,
        help = "Require manifest hashes for partitions and operations; enforce verification and fail if any required hash is missing."
    )]
    pub(super) strict: bool,

    /// Run lightweight sanity checks on output images (e.g., detect all-zero images)
    #[clap(
        long,
        help = "Run quick sanity checks on output images and fail on obviously invalid content (e.g., all zeros)."
    )]
    pub(super) sanity: bool,

    /// Positional argument for the payload file
    #[clap(value_hint = ValueHint::FilePath)]
    #[clap(index = 1, value_name = "PATH")]
    pub(super) positional_payload: Option<PathBuf>,

    /// Internal flag to suppress output
    #[clap(skip)]
    pub(super) quiet: bool,
}

impl Cmd {
    pub fn run(mut self) -> Result<()> {
        if self.aera { self.quiet = true; }
        Extractor { cmd: &self }.run()
    }
}

#[cfg(test)]
mod tests {
    use super::Cmd;
    use clap::Parser;

    // the argument lists of app.sh and skytool sky-rip
    #[test]
    fn app_arguments_parse() {
        for extra in [&[][..], &["--aera-manifest", "00", "--aera-block-fd", "3"][..]] {
            let mut args = vec!["otaripper", "--aera", "--strict", "-t", "8", "-o", "/tmp/x", "-p", "boot,vendor_boot,dtbo"];
            args.extend_from_slice(extra);
            args.push("ota.zip");
            let cmd = Cmd::try_parse_from(args).unwrap();
            assert!(cmd.aera && cmd.strict);
            assert_eq!(cmd.partitions, ["boot", "vendor_boot", "dtbo"]);
        }
    }

    #[test]
    fn removed_no_open_flag_is_refused() {
        for flag in ["-n", "--no-open"] {
            assert!(Cmd::try_parse_from(["otaripper", flag, "ota.zip"]).is_err());
        }
    }
}
