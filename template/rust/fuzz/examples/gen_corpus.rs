//! Seed-corpus generator for the fuzz targets — EXTEND ME.
//!
//! libFuzzer explores much faster when it starts from structurally-correct
//! inputs instead of discovering your wire formats blind. This program writes
//! such seeds to `corpus/<target>/` (the directory `cargo fuzz` picks up
//! automatically). Run it via `make fuzz-seed`; the Fuzz CI workflow runs it
//! before every fuzzing session.
//!
//! As you add fuzz targets, add a section per target that produces VALID
//! serializations of the objects that target parses, using your library's own
//! API. For example, for a `keys` target that deserializes key material:
//!
//! ```ignore
//! let key_pair = KeyPair::generate()?;
//! write_seed(&base.join("keys"), "key_pair", &key_pair.serialize()?)?;
//! ```
//!
//! If a target dispatches on a selector byte (`match data[0] % N`), prefix
//! each seed with the selector the payload corresponds to.
//!
//! Pass errors on with `?`, so that a seed that was not written fails the run;
//! the Fuzz CI workflow turns that into a warning. A target without its seeds
//! runs all the same and looks no different, while it may never get past the
//! first public key or MAC of an input. `cargo +nightly fuzz coverage <target>`
//! measures how far it got.

use std::error::Error;
use std::fs;
use std::path::Path;

fn write_seed(dir: &Path, name: &str, bytes: &[u8]) -> Result<(), Box<dyn Error>> {
    let path = dir.join(name);
    fs::create_dir_all(dir)
        .and_then(|()| fs::write(&path, bytes))
        .map_err(|e| format!("{}: {e}", path.display()))?;
    println!("wrote {} ({} bytes)", path.display(), bytes.len());
    Ok(())
}

fn main() -> Result<(), Box<dyn Error>> {
    let base = std::env::args().nth(1).unwrap_or_else(|| "corpus".to_string());
    let base = Path::new(&base);

    // --- example target (fuzz_targets/example.rs) ---
    // The placeholder target feeds bytes to the init function as a UTF-8
    // string, so plain strings are already valid seeds. REPLACE this section
    // (together with the target itself) with seeds for your real parsers.
    let dir = base.join("example");
    write_seed(&dir, "ascii", b"hello")?;
    write_seed(&dir, "unicode", "\u{03c0}\u{2205}\u{1f980}".as_bytes())?;
    write_seed(&dir, "empty", b"")?;

    println!("Seed corpus generation complete.");
    Ok(())
}
