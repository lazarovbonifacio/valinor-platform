mock_provider "google" {}
mock_provider "google-beta" {}

variables {
  network_name = "test-gcp-vpc"
  project_id   = "valinor-local-test"
  owner_email  = "sre@valinor.corp"
}

run "validate_network_gcp_outputs" {
  command = plan

  assert {
    condition     = output.network_id != null
    error_message = "Network ID output must be defined"
  }

  assert {
    condition     = output.vpc_id != null
    error_message = "VPC ID output alias must be defined"
  }

  assert {
    condition     = length(output.private_subnet_ids) == 2
    error_message = "Expected 2 private subnets"
  }

  assert {
    condition     = length(output.public_subnet_ids) == 0
    error_message = "Expected 0 public subnets for GCP VPC"
  }

  assert {
    condition     = var.enable_nat == false
    error_message = "enable_nat must default to false"
  }

  assert {
    condition     = output.tags["OwnerEmail"] == "sre@valinor.corp"
    error_message = "OwnerEmail tag must match"
  }

  assert {
    condition     = output.tags["Environment"] == "ephemeral-demo"
    error_message = "Environment tag must match"
  }
}

run "enable_nat_plan" {
  command = plan

  variables {
    enable_nat = true
  }

  assert {
    condition     = var.enable_nat == true
    error_message = "enable_nat must be true in this run"
  }
}
