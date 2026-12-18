terraform {
  required_version = ">= 1.6.0"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = ">= 5.0"
    }
  }
}

module "tags" {
  source = "../tags"

  owner_email = var.owner_email
  created_at  = var.created_at
  ttl_minutes = var.ttl_minutes
}

module "vcn" {
  source  = "oracle-terraform-modules/vcn/oci"
  version = "~> 3.5"

  compartment_id = var.compartment_id
  vcn_name       = var.vcn_name
  vcn_cidrs      = var.vcn_cidrs

  create_internet_gateway = true
  create_nat_gateway      = var.enable_nat
  create_service_gateway  = false

  freeform_tags = module.tags.tags
}

resource "oci_core_subnet" "public" {
  cidr_block     = cidrsubnet(var.vcn_cidrs[0], 8, 1)
  compartment_id = var.compartment_id
  vcn_id         = module.vcn.vcn_id
  display_name   = "${var.vcn_name}-public"
  freeform_tags  = module.tags.tags
}

resource "oci_core_subnet" "private" {
  cidr_block                 = cidrsubnet(var.vcn_cidrs[0], 8, 2)
  compartment_id             = var.compartment_id
  vcn_id                     = module.vcn.vcn_id
  display_name               = "${var.vcn_name}-private"
  prohibit_public_ip_on_vnic = true
  freeform_tags              = module.tags.tags
}
