output "vcn_id" {
  description = "The ID of the VCN that is created"
  value       = module.vcn.vcn_id
}

output "vpc_id" {
  description = "Standardized VPC/VCN ID alias"
  value       = module.vcn.vcn_id
}

output "network_id" {
  description = "Standardized network ID alias"
  value       = module.vcn.vcn_id
}

output "public_subnet_ids" {
  description = "List of public subnet IDs"
  value       = [oci_core_subnet.public.id]
}

output "private_subnet_ids" {
  description = "List of private subnet IDs"
  value       = [oci_core_subnet.private.id]
}

output "tags" {
  description = "Corporate and FinOps tags"
  value       = module.tags.tags
}
