include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../modules//network-azure"
}

inputs = {
  resource_group_name = "rg-valinor-prod"
  vnet_name           = "valinor-azure-vnet"
  vnet_location       = "eastus"
  owner_email         = "sre@valinor.corp"
}
