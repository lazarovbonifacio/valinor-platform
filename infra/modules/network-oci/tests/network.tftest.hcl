mock_provider "oci" {}

variables {
  vcn_name       = "test-oci-vcn"
  compartment_id = "ocid1.compartment.oc1..test"
  owner_email    = "sre@valinor.corp"
}

run "validate_network_oci_outputs" {
  command = plan

  assert {
    condition     = output.vcn_id != null
    error_message = "VCN ID output must be defined"
  }

  assert {
    condition     = output.vpc_id != null
    error_message = "VPC ID alias must be defined"
  }

  assert {
    condition     = length(output.public_subnet_ids) == 1
    error_message = "Expected 1 public subnet"
  }

  assert {
    condition     = length(output.private_subnet_ids) == 1
    error_message = "Expected 1 private subnet"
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

  assert {
    condition     = output.tags["TTLMinutes"] == "60"
    error_message = "TTLMinutes tag must match 60"
  }
}
