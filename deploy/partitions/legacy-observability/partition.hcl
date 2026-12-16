partition "legacy-observability" {
  metadata {
    labels = {
      role = "observability"
      scope = "core"
    }
  }
  deletion_policy = "orphan"
  labels = {
    stack = "k8s"
    component = "legacy-observability"
    topology = "kubernetes"
    managedBy = "guardian"
  }
  sets = ["Core SRE"]
  reconciliation {
    mode = "auto"
    interval = "1m"
  }
  defaults {
    observability {
      enabled = false
    }
    probes {
      enabled = false
    }
  }
}
