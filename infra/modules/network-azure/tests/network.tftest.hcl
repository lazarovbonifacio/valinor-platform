mock_provider "azurerm" {
  mock_resource "azurerm_public_ip" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/publicIPAddresses/pip"
    }
  }
  mock_resource "azurerm_nat_gateway" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/natGateways/nat"
    }
  }
  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/vnet/subnets/snet"
    }
  }
}

variables {
  vnet_name           = "test-az-vnet"
  resource_group_name = "rg-valinor-test"
  owner_email         = "sre@valinor.corp"
}

run "validate_network_azure_outputs" {
  command = plan

  assert {
    condition     = output.vnet_id != null
    error_message = "VNet ID output must be defined"
  }

  assert {
    condition     = output.vpc_id != null
    error_message = "VPC ID alias must be defined"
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
    error_message = "OwnerEmail tag must match"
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
