use std::error::Error;
use std::fs;
use std::path::{Path, PathBuf};

pub type TestResult<T = ()> = Result<T, Box<dyn Error>>;

pub struct Scratch(PathBuf);

impl Scratch {
    pub fn new(test: &str) -> TestResult<Self> {
        let name = format!("dqmj1-map-{test}-{}", std::process::id());
        let path = std::env::temp_dir().join(name);
        fs::create_dir(&path)?;
        Ok(Self(path))
    }

    pub fn path(&self) -> &Path {
        &self.0
    }

    pub fn join(&self, name: &str) -> PathBuf {
        self.0.join(name)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        if let Err(err) = fs::remove_dir_all(&self.0) {
            eprintln!("{} left behind: {err}", self.0.display());
        }
    }
}

pub fn repository_map() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../map")
}

pub fn refusal<T>(result: Result<T, impl Error>) -> TestResult<String> {
    match result {
        Ok(_) => Err("accepted".into()),
        Err(err) => Ok(err.to_string()),
    }
}
