include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../modules//state-storage"
}

inputs = {
  bucket_name          = "valinor-tofu-state-azure"
  storage_account_name = "stvalinortfstate"
  resource_group_name  = "rg-valinor-tfstate"
}
