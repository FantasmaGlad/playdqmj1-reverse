use std::error::Error;
use std::fs;
use std::path::PathBuf;

pub type TestResult<T = ()> = Result<T, Box<dyn Error>>;

pub struct Scratch(PathBuf);

impl Scratch {
    pub fn new(test: &str) -> TestResult<Self> {
        let name = format!("dqmj1-link-{test}-{}", std::process::id());
        let path = std::env::temp_dir().join(name);
        fs::create_dir(&path)?;
        Ok(Self(path))
    }

    pub fn join(&self, name: &str) -> PathBuf {
        self.0.join(name)
    }

    pub fn put(&self, name: &str, bytes: impl AsRef<[u8]>) -> TestResult<PathBuf> {
        let path = self.join(name);
        fs::create_dir_all(path.parent().ok_or("no parent")?)?;
        fs::write(&path, bytes)?;
        Ok(path)
    }

    pub fn files(&self) -> TestResult<Vec<String>> {
        let mut names = Vec::new();
        for entry in fs::read_dir(&self.0)? {
            names.push(entry?.file_name().display().to_string());
        }
        names.sort();
        Ok(names)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        if let Err(err) = fs::remove_dir_all(&self.0) {
            eprintln!("{} left behind: {err}", self.0.display());
        }
    }
}

pub fn refusal<T>(result: Result<T, impl Error>) -> TestResult<String> {
    match result {
        Ok(_) => Err("accepted".into()),
        Err(err) => Ok(err.to_string()),
    }
}

pub fn refuses<T>(result: Result<T, impl Error>, reason: impl AsRef<str>) -> TestResult {
    let (found, reason) = (refusal(result)?, reason.as_ref());
    assert!(found.contains(reason), "{reason}: {found}");
    Ok(())
}

pub fn bytes(words: &[u32]) -> Vec<u8> {
    words.iter().flat_map(|word| word.to_le_bytes()).collect()
}
