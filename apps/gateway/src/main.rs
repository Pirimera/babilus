#[tokio::main(flavor = "current_thread")]
async fn main() {
    if let Err(stage) = babilus_runtime::serve_gateway().await {
        eprintln!("Gateway unavailable at {}.", stage.0);
        std::process::exit(1);
    }
}
