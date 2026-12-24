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

#[derive(Debug)]
pub struct Workshop(PathBuf);

impl Workshop {
    pub fn beside(target: &Path) -> Result<Self, LinkError> {
        let path = sibling(target, "link")?;
        fs::create_dir(&path).map_err(LinkError::at(&path))?;
        Ok(Self(path))
    }

    pub fn path(&self) -> &Path {
        &self.0
    }

    pub fn write(&self, name: &str, bytes: &[u8]) -> Result<(), LinkError> {
        let path = self.0.join(name);
        fs::write(&path, bytes).map_err(LinkError::at(&path))
    }
}

impl Drop for Workshop {
    fn drop(&mut self) {
        if let Err(cause) = fs::remove_dir_all(&self.0) {
            eprintln!("warning: {} left behind: {cause}", self.0.display());
        }
    }
}

pub fn write_text(target: &Path, text: &str) -> Result<(), LinkError> {
    let mut staged = Staged::new(target)?;
    let path = staged.path().to_path_buf();
    staged
        .write_all(text.as_bytes())
        .map_err(LinkError::at(&path))?;
    staged.publish()
}
