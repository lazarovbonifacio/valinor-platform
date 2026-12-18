variable "resource_group_name" {
  description = "The name of the resource group in which to create the virtual network"
  type        = string
}

variable "vnet_name" {
  description = "Name of the vnet to create"
  type        = string
  default     = "valinor-vnet"
}

variable "vnet_location" {
  description = "The location of the vnet to create"
  type        = string
  default     = "eastus"
}

variable "address_space" {
  description = "The address space that is used by the virtual network"
  type        = list(string)
  default     = ["10.0.0.0/16"]
}

variable "subnet_names" {
  description = "A list of public and private subnets inside the vNet"
  type        = list(string)
  default     = ["public-subnet-1", "public-subnet-2", "private-subnet-1", "private-subnet-2"]
}

variable "subnet_prefixes" {
  description = "The address prefix to use for the subnets"
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24", "10.0.10.0/24", "10.0.20.0/24"]
}

variable "enable_nat" {
  description = "Standardized input: Should be true if you want to provision NAT Gateway"
  type        = bool
  default     = false
}

# FinOps Mandatory Tags inputs
variable "owner_email" {
  description = "Email of the requester / owner"
  type        = string
  validation {
    condition     = can(regex("^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}$", var.owner_email))
    error_message = "OwnerEmail must be a valid email containing '@' and domain."
  }
}

variable "created_at" {
  description = "ISO-8601 UTC timestamp of creation"
  type        = string
  default     = ""
}

variable "ttl_minutes" {
  description = "Time to live in minutes"
  type        = number
  default     = 60
}
