//! Generate the bounded metric label set from the same spec used by the API clients.
use sha2::{Digest, Sha256};
use std::{collections::BTreeSet, env, fmt::Write, fs, path::PathBuf};
use yaml_serde::Value;
fn main() {
    const SPEC: &str = "../../contracts/openapi.yaml";
    println!("cargo:rerun-if-changed={SPEC}");
    let doc: Value = yaml_serde::from_str(&fs::read_to_string(SPEC).expect("OpenAPI file"))
        .expect("OpenAPI YAML");
    let mut ids = BTreeSet::new();
    let mut code = String::from(
        "fn operation_id(method:&str,path:&str)->Option<&'static str>{match (method,path){\n",
    );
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
        }
    }
    assert_eq!(
        ids.len(),
        57,
        "Review gateway coverage before accepting an operation set change"
    );
    code.push_str("_=>None}}\n");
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
        14,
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
