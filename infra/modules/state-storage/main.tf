terraform {
  required_version = ">= 1.6.0"
}

variable "bucket_name" {
  type        = string
  description = "Name of the state bucket"
}

variable "dynamodb_table_name" {
  type        = string
  description = "Name of the DynamoDB table for lock management"
  default     = ""
}

variable "location" {
  type        = string
  description = "Location/region of the state storage"
  default     = ""
}

variable "storage_account_name" {
  type        = string
  description = "Name of the Azure storage account"
  default     = ""
}

variable "resource_group_name" {
  type        = string
  description = "Name of the Azure resource group"
  default     = ""
}

output "bucket_name" {
  value = var.bucket_name
}
