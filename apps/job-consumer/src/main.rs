#[tokio::main(flavor = "current_thread")]
async fn main() {
    if let Err(stage) = babilus_runtime::start_consumer().await {
        eprintln!("Consumer unavailable at {}.", stage.0);
        std::process::exit(1);
    }
}
