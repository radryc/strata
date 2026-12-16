partition "divb-shared" {
  metadata {
    labels = {
      role = "division"
      division = "DivisionB"
      department = "DepartmentB"
      owner = "userb"
    }
  }
  deletion_policy = "destroy"
  labels = {
    stack = "multicloud"
    component = "divb-shared"
    topology = "aws-gcp-k8s"
    managedBy = "guardian"
  }
  reconciliation {
    mode = "auto"
    interval = "30s"
  }
  defaults {
    observability {
      enabled = true
      auto_instrument = "otelc"
      cloudwatch = "auto"
    }
    probes {
      enabled = true
      interval = "30s"
      timeout = "3s"
      retries = 2
      http_paths = ["/healthz"]
      tcp_ports = [8080]
      max_targets = 50
      allow_external = false
    }
  }
}
