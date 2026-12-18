mock_provider "aws" {}

variables {
  name        = "test-aws-vpc"
  cidr_block  = "10.0.0.0/16"
  owner_email = "sre@valinor.corp"
}

run "validate_network_aws_outputs" {
  command = plan

  assert {
    condition     = output.vpc_id != null
    error_message = "VPC ID output must be defined"
  }

  assert {
    condition     = output.network_id != null
    error_message = "Network ID output alias must be defined"
  }

  assert {
    condition     = length(output.public_subnet_ids) == 2
    error_message = "Expected 2 public subnet IDs"
  }

  assert {
    condition     = length(output.private_subnet_ids) == 2
    error_message = "Expected 2 private subnet IDs"
  }

  assert {
    condition     = var.enable_nat == false
    error_message = "enable_nat must default to false"
  }

  assert {
    condition     = output.tags["OwnerEmail"] == "sre@valinor.corp"
    error_message = "OwnerEmail tag must be preserved"
  }

  assert {
    condition     = output.tags["Environment"] == "ephemeral-demo"
    error_message = "Environment tag must be ephemeral-demo"
  }

  assert {
    condition     = output.tags["TTLMinutes"] == "60"
    error_message = "TTLMinutes tag must be 60"
  }
}
