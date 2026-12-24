use dqmj1_link::place::Pool;

#[test]
fn a_piece_takes_the_smallest_hole_that_holds_it() {
    let mut pool = Pool::default();
    pool.add(0x100, 0x140);
    pool.add(0x200, 0x210);
    pool.add(0x300, 0x300);
    assert_eq!(pool.holes().len(), 2);
    assert_eq!(pool.smallest(12, 4), Some(0x200));
    assert_eq!(pool.smallest(4, 4), Some(0x20C));
    assert_eq!(pool.smallest(4, 4), Some(0x100));
    assert_eq!(pool.smallest(0x3D, 1), None);
    assert_eq!(pool.smallest(0x3C, 4), Some(0x104));
    assert_eq!(pool.smallest(1, 1), None);
}

#[test]
fn a_piece_respects_its_alignment() {
    let mut pool = Pool::default();
    pool.add(0x102, 0x110);
    assert_eq!(pool.first(4, 8), Some(0x108));
    assert_eq!(pool.first(8, 8), None);
    assert_eq!(pool.first(4, 1), Some(0x10C));
    let mut end = Pool::default();
    end.add(u32::MAX - 2, u32::MAX);
    assert_eq!(end.first(4, 4), None);
}
