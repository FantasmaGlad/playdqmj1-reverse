mod body;
mod constants;
mod liveness;
mod references;
mod table;
mod value;
mod walk;

pub use body::{Body, Defect, Step};
pub use liveness::{ARGUMENTS, KEPT_BY_CALLS, Live, Needs, RESULT, live, live_after};
pub use references::{Reference, References, references};
pub use value::Origin;
pub use walk::{trace, trace_with};
