variable "image_registry" {
  type    = string
  default = "ghcr.io/radryc/strata"
}

variable "image_tag" {
  type    = string
  default = "latest"
}

variable "namespace" {
  type    = string
  default = "strata"
}

variable "target_pusher" {
  type    = string
  default = "k8s-main"
}

variable "cluster" {
  type    = string
  default = "k8s-main"
}
