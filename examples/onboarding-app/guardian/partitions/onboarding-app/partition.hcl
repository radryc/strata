partition "onboarding-app" {
  metadata {
    labels = {
      role = "application"
    }
  }
  deletion_policy = "destroy"
  labels = {
    stack = "k8s"
    component = "onboarding-app"
    topology = "kubernetes"
    managedBy = "guardian"
  }
  reconciliation {
    mode = "auto"
    interval = "1m"
  }
  defaults {
    observability {
      enabled = false
    }
    probes {
      enabled = true
      interval = "30s"
      timeout = "3s"
      retries = 2
      http_paths = ["/healthz", "/"]
      tcp_ports = [8080]
      max_targets = 20
      allow_external = false
    }
  }
}
