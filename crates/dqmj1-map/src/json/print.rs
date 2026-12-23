use super::Value;

pub fn inline(value: &Value) -> String {
    let mut out = String::new();
    print(value, &mut out);
    out
}

pub fn one_entry_per_line(document: &Value) -> String {
    let Value::Object(members) = document else {
        return format!("{}\n", inline(document));
    };
    let mut out = String::from("{\n");
    for (index, (name, value)) in members.iter().enumerate() {
        out.push_str("  ");
        quote(name, &mut out);
        out.push_str(": ");
        match value {
            Value::List(items) if !items.is_empty() => {
                out.push_str("[\n");
                separated(items, ",\n", &mut out, |item, out| {
                    out.push_str("    ");
                    print(item, out);
                });
                out.push_str("\n  ]");
            }
            _ => print(value, &mut out),
        }
        out.push_str(if index + 1 < members.len() {
            ",\n"
        } else {
            "\n"
        });
    }
    out.push_str("}\n");
    out
}

fn separated<T>(items: &[T], separator: &str, out: &mut String, write: impl Fn(&T, &mut String)) {
    for (index, item) in items.iter().enumerate() {
        if index > 0 {
            out.push_str(separator);
        }
        write(item, out);
    }
}

fn print(value: &Value, out: &mut String) {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(value) => out.push_str(if *value { "true" } else { "false" }),
        Value::Number(number) => out.push_str(&number.to_string()),
        Value::Text(text) => quote(text, out),
        Value::List(items) => {
            out.push('[');
            separated(items, ", ", out, print);
            out.push(']');
        }
        Value::Object(members) => {
            out.push('{');
            separated(members, ", ", out, |(name, value), out| {
                quote(name, out);
                out.push_str(": ");
                print(value, out);
            });
            out.push('}');
        }
    }
}

fn quote(text: &str, out: &mut String) {
    out.push('"');
    for character in text.chars() {
        if matches!(character, '"' | '\\') {
            out.push('\\');
        }
        out.push(character);
    }
    out.push('"');
}
