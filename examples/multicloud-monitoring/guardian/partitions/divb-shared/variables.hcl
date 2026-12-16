variable "app_build_context" {
  type    = string
  default = "app"
}

variable "aws_url_a" {
  type    = string
  default = ""
}

variable "aws_url_b" {
  type    = string
  default = ""
}

variable "gcp_project" {
  type    = string
  default = "example-project"
}

variable "gcp_pusher" {
  type    = string
  default = "gcp-example-project"
}

variable "gcp_region" {
  type    = string
  default = "europe-west1"
}

variable "gcp_url_a" {
  type    = string
  default = ""
}

variable "gcp_url_b" {
  type    = string
  default = ""
}

variable "image_registry" {
  type    = string
  default = "registry.strata.local:5000"
}

variable "k8s_cluster" {
  type    = string
  default = "k8s-main"
}

variable "k8s_namespace" {
  type    = string
  default = "div-demo"
}

variable "k8s_pusher" {
  type    = string
  default = "k8s-main"
}

variable "otlp_endpoint" {
  type    = string
  default = "http://k8s-svc-compute-k8s-main-otel-opentelemetry-collector-collector.otel.svc.cluster.local:4318"
}

variable "otlp_headers" {
  type    = string
  default = ""
}
