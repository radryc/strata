partition "opentelemetry" {
  metadata {
    labels = {
      role = "observability"
    }
  }
  deletion_policy = "orphan"
  labels = {
    stack = "k8s"
    component = "opentelemetry"
    topology = "kubernetes"
    managedBy = "guardian"
  }
  sets = ["Core SRE"]
  reconciliation {
    mode = "auto"
    interval = "1m"
  }
  defaults {
    probes {
      enabled = true
    }
  }
}
