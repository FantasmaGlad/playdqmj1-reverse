use std::io::{self, Read};

use dqmj1_extract::rom::read_at_most;

struct Counted<R> {
    source: R,
    read: usize,
}

impl<R: Read> Read for Counted<R> {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        let count = self.source.read(buffer)?;
        self.read += count;
        Ok(count)
    }
}

fn endless() -> Counted<io::Repeat> {
    Counted {
        source: io::repeat(7),
        read: 0,
    }
}

#[test]
fn a_file_that_announces_too_much_is_not_read() -> io::Result<()> {
    let mut source = endless();
    assert_eq!(read_at_most(&mut source, 101, 100)?, None);
    assert_eq!(source.read, 0);
    Ok(())
}

#[test]
fn a_file_that_never_ends_is_left_just_after_the_limit() -> io::Result<()> {
    let mut source = endless();
    assert_eq!(read_at_most(&mut source, 0, 100)?, None);
    assert_eq!(source.read, 101);
    Ok(())
}

#[test]
fn a_file_of_the_exact_limit_is_read_whole() -> io::Result<()> {
    assert_eq!(read_at_most(&[7; 100][..], 100, 100)?, Some(vec![7; 100]));
    assert_eq!(read_at_most(&[7; 101][..], 100, 100)?, None);
    Ok(())
}
