include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../modules//network-gcp"
}

inputs = {
  project_id   = "valinor-platform-prod"
  network_name = "valinor-gcp-vpc"
  owner_email  = "sre@valinor.corp"
  subnets = [
    {
      subnet_name   = "subnet-prod-01"
      subnet_ip     = "10.10.10.0/24"
      subnet_region = "us-central1"
    },
    {
      subnet_name   = "subnet-prod-02"
      subnet_ip     = "10.10.20.0/24"
      subnet_region = "us-central1"
    }
  ]
}
