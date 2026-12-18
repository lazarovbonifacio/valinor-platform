include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../modules//network-oci"
}

inputs = {
  compartment_id = "ocid1.compartment.oc1..aaaaaaaavalgatewaycompartment"
  vcn_name       = "valinor-oci-vcn"
  owner_email    = "sre@valinor.corp"
}
