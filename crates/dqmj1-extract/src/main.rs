use std::env;
use std::path::Path;
use std::process::ExitCode;

use dqmj1_extract::ExtractError;
use dqmj1_extract::unpack::{UnpackOptions, unpack_rom_path};
use dqmj1_extract::verify::verify_rom_path;

fn run() -> Result<(), ExtractError> {
    let args: Vec<String> = env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("verify") => {
            let rom = args.get(1).ok_or_else(|| {
                ExtractError::Usage("usage: dqmj1-extract verify <rom.nds>".to_owned())
            })?;
            let report = verify_rom_path(Path::new(rom))?;
            println!("status=OK");
            println!("title={}", report.title);
            println!("game_code={}", report.game_code);
            println!("region={:?}", report.region);
            println!("rom_size={}", report.rom_size);
            println!("sha256={}", report.sha256);
            println!("fat_entries={}", report.fat_entries);
            println!("nitrofs_files={}", report.nitrofs_files);
            println!("arm9_overlays={}", report.arm9_overlays);
            println!("fpk_archives={}", report.fpk_archives);
            println!("fpk_inner_files={}", report.fpk_inner_files);
            println!("banner_present={}", report.banner_present);
            Ok(())
        }
        Some("unpack") => {
            let rom = args.get(1).ok_or_else(|| {
                ExtractError::Usage(
                    "usage: dqmj1-extract unpack <rom.nds> <out_dir> [--unpack-fpk]".to_owned(),
                )
            })?;
            let out = args.get(2).ok_or_else(|| {
                ExtractError::Usage(
                    "usage: dqmj1-extract unpack <rom.nds> <out_dir> [--unpack-fpk]".to_owned(),
                )
            })?;
            let unpack_fpk = args.iter().skip(3).any(|flag| flag == "--unpack-fpk");
            let report =
                unpack_rom_path(Path::new(rom), Path::new(out), UnpackOptions { unpack_fpk })?;
            println!("status=OK");
            println!("files_written={}", report.files_written);
            println!("manifest_sha256={}", report.manifest_sha256);
            Ok(())
        }
        _ => Err(ExtractError::Usage(
            "usage: dqmj1-extract <verify <rom.nds> | unpack <rom.nds> <out_dir> [--unpack-fpk]>"
                .to_owned(),
        )),
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("error: {err}");
            ExitCode::FAILURE
        }
    }
}
