terraform {
  required_version = ">= 1.6.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 3.0"
    }
  }
}

module "tags" {
  source = "../tags"

  owner_email = var.owner_email
  created_at  = var.created_at
  ttl_minutes = var.ttl_minutes
}

module "vnet" {
  source  = "Azure/vnet/azurerm"
  version = "~> 4.1"

  use_for_each        = true
  vnet_name           = var.vnet_name
  resource_group_name = var.resource_group_name
  vnet_location       = var.vnet_location
  address_space       = var.address_space
  subnet_names        = var.subnet_names
  subnet_prefixes     = var.subnet_prefixes

  tags = module.tags.tags
}

resource "azurerm_public_ip" "nat_ip" {
  count               = var.enable_nat ? 1 : 0
  name                = "${var.vnet_name}-nat-ip"
  location            = var.vnet_location
  resource_group_name = var.resource_group_name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = module.tags.tags
}

resource "azurerm_nat_gateway" "nat_gw" {
  count               = var.enable_nat ? 1 : 0
  name                = "${var.vnet_name}-nat-gw"
  location            = var.vnet_location
  resource_group_name = var.resource_group_name
  sku_name            = "Standard"
  tags                = module.tags.tags
}

resource "azurerm_nat_gateway_public_ip_association" "nat_assoc" {
  count                = var.enable_nat ? 1 : 0
  nat_gateway_id       = azurerm_nat_gateway.nat_gw[0].id
  public_ip_address_id = azurerm_public_ip.nat_ip[0].id
}

resource "azurerm_subnet_nat_gateway_association" "private" {
  for_each = var.enable_nat ? toset(["private-subnet-1", "private-subnet-2"]) : toset([])

  subnet_id      = lookup(module.vnet.vnet_subnets_name_id, each.key, null)
  nat_gateway_id = azurerm_nat_gateway.nat_gw[0].id
}
