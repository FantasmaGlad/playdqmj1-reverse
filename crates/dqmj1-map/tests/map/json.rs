use dqmj1_map::json::{MAX_REFUSALS, Schema, Value, one_entry_per_line, parse};

use crate::support::{TestResult, refusal};

#[test]
fn a_document_is_written_as_it_was_read() -> TestResult {
    let text = "{\n  \"a\": [\n    {\"b\": \"x \\\"y\\\\\", \"c\": [1, 2]},\n    null\n  ],\n  \"d\": []\n}\n";
    assert_eq!(one_entry_per_line(&parse(text)?), text);
    Ok(())
}

#[test]
fn malformed_text_is_refused_with_its_line() -> TestResult {
    let deep = "[".repeat(100_000);
    let cases = [
        ("", "stops early"),
        ("{\n\"a\": 1,\n\"a\": 2}", "line 3: a member is given twice"),
        ("{\"a\" 1}", "a colon is missing"),
        ("{1: 1}", "a member has no name"),
        ("[1 2]", "a comma is missing"),
        ("[1.5]", "not an integer"),
        ("[01]", "starts with a zero"),
        ("[99999999999999999999]", "too large"),
        ("[-1]", "neither text"),
        ("[\"a]", "not closed"),
        ("[\"\\q\"]", "unknown escape"),
        ("[\"\n\"]", "control character"),
        ("[nul]", "unknown word"),
        ("[] []", "after the document"),
        (deep.as_str(), "nested too deeply"),
    ];
    for (text, reason) in cases {
        let found = refusal(parse(text))?;
        assert!(found.contains(reason), "{found}");
    }
    Ok(())
}

#[test]
fn a_document_of_many_members_or_errors_stays_cheap() -> TestResult {
    let members: Vec<String> = (0..100_000)
        .map(|index| format!("\"{index}\": 0"))
        .collect();
    let text = format!("{{{}}}", members.join(","));
    let value = parse(&text)?;
    assert_eq!(value.as_object().map(<[_]>::len), Some(100_000));
    let strict = r#"{"additionalProperties": false, "properties": {}}"#;
    let refused = Schema::new(parse(strict)?)?.refusals(&value);
    assert_eq!(refused.len(), MAX_REFUSALS);
    let zeros = Value::List(vec![Value::Number(0); 100_000]);
    let texts = Schema::new(parse(r#"{"items": {"type": "string"}}"#)?)?;
    assert_eq!(texts.refusals(&zeros).len(), MAX_REFUSALS);
    Ok(())
}

fn refusals(schema: &str, document: &str) -> TestResult<Vec<String>> {
    Ok(Schema::new(parse(schema)?)?.refusals(&parse(document)?))
}

#[test]
fn each_schema_keyword_refuses_what_breaks_it() -> TestResult {
    let cases = [
        (r#"{"type": "object"}"#, "{}", "[]"),
        (r#"{"const": 1}"#, "1", "2"),
        (r#"{"enum": ["a", "b"]}"#, "\"b\"", "\"c\""),
        (r#"{"minimum": 1}"#, "1", "0"),
        (r#"{"minLength": 1}"#, "\"a\"", "\"\""),
        (r#"{"maxLength": 1}"#, "\"a\"", "\"ab\""),
        (r#"{"pattern": "^0x[0-9a-f]{2}$"}"#, "\"0xf0\"", "\"0xF0\""),
        (
            r#"{"pattern": "^[a-z][a-z0-9_]{2,4}$"}"#,
            "\"ab_1\"",
            "\"ab\"",
        ),
        (
            r#"{"pattern": "^crates/[a-z0-9_/-]+\\.rs::[A-Za-z0-9_:]+$"}"#,
            "\"crates/sim/src/rng.rs::GameRng::next\"",
            "\"crates/sim/src/rng/rs::next\"",
        ),
        (r#"{"uniqueItems": true}"#, "[1, 2]", "[1, 1]"),
        (r#"{"items": {"type": "integer"}}"#, "[1]", "[1, \"a\"]"),
        (r#"{"required": ["a"]}"#, "{\"a\": 1}", "{}"),
        (
            r#"{"additionalProperties": false, "properties": {"a": {}}}"#,
            "{\"a\": 1}",
            "{\"b\": 1}",
        ),
        (
            r#"{"properties": {"a": {"type": "null"}}}"#,
            "{\"a\": null}",
            "{\"a\": 1}",
        ),
        (r#"{"anyOf": [{"const": 1}, {"const": 2}]}"#, "2", "3"),
        (
            r##"{"$defs": {"one": {"const": 1}}, "$ref": "#/$defs/one"}"##,
            "1",
            "2",
        ),
    ];
    for (schema, fits, breaks) in cases {
        assert_eq!(refusals(schema, fits)?, Vec::<String>::new(), "{schema}");
        assert_eq!(refusals(schema, breaks)?.len(), 1, "{schema}");
    }
    Ok(())
}

#[test]
fn a_schema_with_an_unsupported_rule_is_refused() -> TestResult {
    for schema in [
        "[]",
        r#"{"maximum": 1}"#,
        r#"{"items": {"format": "date"}}"#,
        r#"{"pattern": "a+"}"#,
        r#"{"pattern": "^a*$"}"#,
        r#"{"pattern": "^\\d$"}"#,
        r#"{"additionalProperties": true}"#,
        r##"{"$ref": "#/$defs/absent"}"##,
    ] {
        assert!(Schema::new(parse(schema)?).is_err(), "{schema}");
    }
    Ok(())
}

#[test]
fn a_value_answers_only_for_its_kind() {
    let text = Value::text("a");
    assert_eq!(text.as_text(), Some("a"));
    assert!(text.as_number().is_none() && text.as_list().is_none() && text.get("a").is_none());
}
