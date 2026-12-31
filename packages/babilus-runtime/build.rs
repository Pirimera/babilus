//! Generate the bounded metric label set from the same spec used by the API clients.
use sha2::{Digest, Sha256};
use std::{collections::BTreeSet, env, fmt::Write, fs, path::PathBuf};
use yaml_serde::Value;

/// What the console listener requires. An admin operation without a role stops the build.
fn console_access(path: &str, id: &str, op: &Value) -> String {
    let session = op["security"].as_sequence().is_some_and(|items| {
        items
            .iter()
            .any(|item| item.get("consoleSession").is_some())
    });
    let role = op["x-required-role"].as_str();
    let admin = path.starts_with("/v1/admin/");
    let console = path.starts_with("/v1/console/");
    assert!(
        !admin || (session && role.is_some()),
        "Assign x-required-role and consoleSession to {id}"
    );
    assert!(
        admin || console || (!session && role.is_none()),
        "Only admin and console operations accept a session, not {id}"
    );
    assert!(session || role.is_none(), "A role needs a session on {id}");
    let role = match role {
        _ if path == "/health" => return "console::Access::Public".into(),
        _ if path == "/ready" => {
            assert_eq!(op["x-console-required-role"].as_str(), Some("viewer"));
            "Viewer"
        }
        _ if !admin && !console => return "console::Access::Unserved".into(),
        _ if !session => return "console::Access::Public".into(),
        None | Some("viewer") => "Viewer",
        Some("operator") => "Operator",
        Some("admin") => "Admin",
        Some(other) => panic!("Unknown role {other} on {id}"),
    };
    format!("console::Access::Session(babilus_core::identity::Role::{role})")
}

fn main() {
    const SPEC: &str = "../../contracts/openapi.yaml";
    println!("cargo:rerun-if-changed={SPEC}");
    let doc: Value = yaml_serde::from_str(&fs::read_to_string(SPEC).expect("OpenAPI file"))
        .expect("OpenAPI YAML");
    let mut ids = BTreeSet::new();
    let mut code = String::from(
        "fn operation_id(method:&str,path:&str)->Option<&'static str>{match (method,path){\n",
    );
    let mut access = String::from("fn access(id:&str)->console::Access{match id{\n");
    for (path, item) in doc["paths"].as_mapping().expect("paths") {
        let path = path.as_str().expect("path");
        for (method, op) in item.as_mapping().expect("path item") {
            let method = method.as_str().expect("method").to_ascii_uppercase();
            if !matches!(
                method.as_str(),
                "GET" | "POST" | "PUT" | "DELETE" | "PATCH" | "OPTIONS" | "HEAD" | "TRACE"
            ) {
                continue;
            }
            let id = op["operationId"].as_str().expect("operationId");
            assert!(ids.insert(id), "Duplicate operationId {id}");
            writeln!(code, "({method:?},{path:?})=>Some({id:?}),").unwrap();
            writeln!(access, "{id:?}=>{},", console_access(path, id, op)).unwrap();
        }
    }
    assert_eq!(
        ids.len(),
        108,
        "Review gateway coverage before accepting an operation set change"
    );
    code.push_str("_=>None}}\n");
    code.push_str(&access);
    code.push_str("_=>console::Access::Unserved}}\n");
    // Compile the same migration ledger as the reference service, never migration SQL.
    const MIGRATIONS: &str = "../../database/migrations";
    println!("cargo:rerun-if-changed={MIGRATIONS}");
    let mut files: Vec<_> = fs::read_dir(MIGRATIONS)
        .unwrap()
        .map(|entry| entry.unwrap().path())
        .filter(|p| p.extension().is_some_and(|ext| ext == "sql"))
        .collect();
    files.sort();
    assert_eq!(
        files.len(),
        19,
        "Review the runtime schema before changing its version"
    );
    code.push_str("const LEDGER:&[(&str,&str)]=&[");
    for (i, path) in files.iter().enumerate() {
        let name = path.file_name().unwrap().to_str().unwrap();
        assert!(name.starts_with(&format!("{:03}_", i + 1)));
        let sql = fs::read_to_string(path)
            .expect("migration SQL")
            .replace("\r\n", "\n");
        let mut checksum = String::new();
        for byte in Sha256::digest(sql.as_bytes()) {
            write!(checksum, "{byte:02x}").unwrap();
        }
        writeln!(code, "({name:?},{checksum:?}),").unwrap();
    }
    code.push_str("];\n");
    fs::write(
        PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("contract.rs"),
        code,
    )
    .unwrap();
}
