use dqmj1_map::json::{Value, inline};

#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct Report(Vec<(String, Value)>);

impl Report {
    pub fn new(status: &str, action: &str) -> Self {
        Self::default()
            .text("status", status)
            .text("action", action)
    }

    #[must_use]
    pub fn text(self, name: &str, text: impl Into<String>) -> Self {
        self.value(name, Value::text(text))
    }

    #[must_use]
    pub fn count(self, name: &str, count: impl TryInto<u64>) -> Self {
        self.value(name, Value::Number(count.try_into().unwrap_or(u64::MAX)))
    }

    #[must_use]
    pub fn names(self, name: &str, names: impl IntoIterator<Item = String>) -> Self {
        self.value(
            name,
            Value::List(names.into_iter().map(Value::Text).collect()),
        )
    }

    fn value(mut self, name: &str, value: Value) -> Self {
        self.0.push((name.to_owned(), value));
        self
    }

    pub fn print(&self, as_json: bool) -> String {
        if as_json {
            return format!("{}\n", inline(&Value::Object(self.0.clone())));
        }
        let shown = self.0.iter().map(|(name, value)| match value {
            Value::Text(text) => format!("{name}={text}"),
            Value::Number(number) => format!("{name}={number}"),
            Value::List(items) => {
                let items: Vec<&str> = items.iter().filter_map(Value::as_text).collect();
                format!(
                    "{name}={}",
                    if items.is_empty() {
                        "none".to_owned()
                    } else {
                        items.join(",")
                    }
                )
            }
            other => format!("{name}={}", inline(other)),
        });
        shown.collect::<Vec<_>>().join("\n") + "\n"
    }
}
