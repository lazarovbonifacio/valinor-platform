variable "compartment_id" {
  description = "The OCID of the compartment to contain the VCN"
  type        = string
}

variable "vcn_name" {
  description = "User-friendly name of to use for the vcn to be appended to the label_prefix"
  type        = string
  default     = "valinor-vcn"
}

variable "vcn_cidrs" {
  description = "The list of IPv4 CIDR blocks the VCN will use"
  type        = list(string)
  default     = ["10.0.0.0/16"]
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
