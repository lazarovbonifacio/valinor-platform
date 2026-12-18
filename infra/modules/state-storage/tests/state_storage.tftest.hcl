variables {
  bucket_name = "test-valinor-tfstate"
}

run "validate_state_storage_output" {
  command = plan

  assert {
    condition     = output.bucket_name == "test-valinor-tfstate"
    error_message = "bucket_name output must match input variable"
  }
}
