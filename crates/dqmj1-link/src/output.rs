use std::ffi::OsString;
use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process;

use crate::LinkError;

fn sibling(target: &Path, suffix: &str) -> Result<PathBuf, LinkError> {
    let name = target.file_stem();
    let unnamed = || LinkError::refused(format!("{} names no file", target.display()));
    let mut sibling = OsString::from(".");
    sibling.push(name.ok_or_else(unnamed)?);
    sibling.push(format!(".{suffix}-{}", process::id()));
    if let Some(extension) = target.extension() {
        sibling.push(".");
        sibling.push(extension);
    }
    Ok(target.with_file_name(sibling))
}

#[derive(Debug)]
pub struct Staged {
    path: PathBuf,
    target: PathBuf,
    file: File,
    kept: bool,
}

impl Staged {
    pub fn new(target: &Path) -> Result<Self, LinkError> {
        let path = sibling(target, "partial")?;
        let file = File::create_new(&path).map_err(LinkError::at(&path))?;
        Ok(Self {
            path,
            target: target.to_path_buf(),
            file,
            kept: false,
        })
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub fn publish(mut self) -> Result<(), LinkError> {
        self.file.sync_all().map_err(LinkError::at(&self.path))?;
        fs::rename(&self.path, &self.target).map_err(LinkError::at(&self.target))?;
        self.kept = true;
        Ok(())
    }
}

impl Write for Staged {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.file.write(bytes)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.file.flush()
    }
}

impl Drop for Staged {
    fn drop(&mut self) {
        if !self.kept
            && let Err(cause) = fs::remove_file(&self.path)
        {
            eprintln!("warning: {} left behind: {cause}", self.path.display());
        }
    }
}
