partition "guardian" {
  metadata {
    labels = {
      role = "platform"
    }
  }
  deletion_policy = "orphan"
  labels = {
    stack = "k8s"
    component = "guardian"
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
