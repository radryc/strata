intent "legacy-observability" {
  intent_type = "standard"
  target_pusher = var.target_pusher
  locked = false
  target {
    cluster = var.cluster
    namespace = var.namespace
  }
  asset "k8s-top" {
    type = "K8sResource"
    payload = {
      k8s = "/partitions/legacy-observability/payloads/k8s-top.yaml"
    }
    properties = {
      namespace = "${var.namespace}"
    }
  }
  asset "prometheus" {
    type = "K8sResource"
    payload = {
      k8s = "/partitions/legacy-observability/payloads/prometheus.yaml"
    }
    properties = {
      namespace = "${var.namespace}"
    }
  }
  asset "grafana-dashboards" {
    type = "K8sResource"
    payload = {
      k8s = "/partitions/legacy-observability/payloads/grafana-dashboards.yaml"
    }
    properties = {
      namespace = "${var.namespace}"
    }
  }
  asset "grafana" {
    type = "K8sResource"
    payload = {
      k8s = "/partitions/legacy-observability/payloads/grafana.yaml"
    }
    properties = {
      namespace = "${var.namespace}"
    }
  }
}
