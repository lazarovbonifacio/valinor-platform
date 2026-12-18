include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../modules//state-storage"
}

inputs = {
  bucket_name         = "valinor-tofu-state-aws"
  dynamodb_table_name = "valinor-tofu-locks"
}
