intent "platform" {
  intent_type = "standard"
  target_pusher = var.target_pusher
  locked = false
  target {
    cluster = var.cluster
    namespace = var.namespace
  }
  asset "otel-collector" {
    type = "Compute"
    properties = {
      image = "otel/opentelemetry-collector-contrib:0.121.0"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "otlp-grpc"
          containerPort = 4317
          servicePort = 4317
        },
        {
          name = "otlp-http"
          containerPort = 4318
          servicePort = 4318
        },
        {
          name = "health"
          containerPort = 13133
          servicePort = 13133
        },
        {
          name = "metrics"
          containerPort = 8888
          servicePort = 8888
        },
      ]
    }
  }
  asset "otel-collector-health" {
    type = "Probe"
    depends_on = ["otel-collector"]
    properties = {
      target = "otel-collector"
      type = "http"
      url = "http://otel-collector.${var.namespace}.svc.cluster.local:13133/"
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
}
