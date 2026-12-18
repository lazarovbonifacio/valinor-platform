variable "name" {
  description = "Name to be used on all the resources as identifier"
  type        = string
  default     = "valinor-vpc"
}

variable "cidr_block" {
  description = "The IPv4 CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "azs" {
  description = "A list of availability zones in the region"
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]
}

variable "private_subnets" {
  description = "A list of private subnets inside the VPC"
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24"]
}

variable "public_subnets" {
  description = "A list of public subnets inside the VPC"
  type        = list(string)
  default     = ["10.0.101.0/24", "10.0.102.0/24"]
}

variable "enable_nat" {
  description = "Standardized input: Should be true if you want to provision NAT Gateways"
  type        = bool
  default     = false
}

variable "enable_nat_gateway" {
  description = "Should be true if you want to provision NAT Gateways for each of your private networks"
  type        = bool
  default     = false
}

variable "single_nat_gateway" {
  description = "Should be true if you want to provision a single shared NAT Gateway"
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
