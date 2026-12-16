intent "platform" {
  intent_type = "standard"
  target_pusher = var.target_pusher
  locked = false
  target {
    cluster = var.cluster
    namespace = var.namespace
  }
  asset "monofs-server" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/monofs-server:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      existingDeploymentName = "node-a"
      existingServiceName = "monofs-server"
      ports = [
        {
          name = "api"
          containerPort = 9000
          servicePort = 9000
        },
        {
          name = "raft"
          containerPort = 7000
          servicePort = 7000
        },
      ]
    }
  }
  asset "node-b" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/monofs-server:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "api"
          containerPort = 9000
          servicePort = 9000
        },
        {
          name = "diagnostics"
          containerPort = 9100
          servicePort = 9100
        },
      ]
    }
  }
  asset "node-c" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/monofs-server:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "api"
          containerPort = 9000
          servicePort = 9000
        },
        {
          name = "diagnostics"
          containerPort = 9100
          servicePort = 9100
        },
      ]
    }
  }
  asset "monofs-router" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/monofs-router:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      existingDeploymentName = "router-a"
      existingServiceName = "monofs-router"
      ports = [
        {
          name = "grpc"
          containerPort = 9090
          servicePort = 9090
        },
        {
          name = "http"
          containerPort = 8080
          servicePort = 8080
        },
      ]
    }
  }
  asset "router-b" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/monofs-router:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "grpc"
          containerPort = 9090
          servicePort = 9090
        },
        {
          name = "http"
          containerPort = 8080
          servicePort = 8080
        },
      ]
    }
  }
  asset "monofs-fetcher" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/monofs-fetcher:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      existingDeploymentName = "fetcher-a"
      existingServiceName = "monofs-fetcher"
      ports = [
        {
          name = "http"
          containerPort = 9200
          servicePort = 9200
        },
      ]
    }
  }
  asset "fetcher-b" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/monofs-fetcher:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "http"
          containerPort = 9200
          servicePort = 9200
        },
      ]
    }
  }
  asset "monofs-s3" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/s3-emulator:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "s3"
          containerPort = 9000
          servicePort = 9000
        },
      ]
    }
  }
  asset "monofs-router-health" {
    type = "Probe"
    depends_on = ["monofs-router"]
    properties = {
      target = "monofs-router"
      type = "http"
      url = "http://monofs-router.${var.namespace}.svc.cluster.local:8080/health"
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
  asset "router-b-health" {
    type = "Probe"
    depends_on = ["router-b"]
    properties = {
      target = "router-b"
      type = "http"
      url = "http://router-b.${var.namespace}.svc.cluster.local:8080/health"
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
  asset "monofs-server-health" {
    type = "Probe"
    depends_on = ["monofs-server"]
    properties = {
      target = "monofs-server"
      type = "tcp"
      address = "monofs-server.${var.namespace}.svc.cluster.local"
      port = 9000
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
  asset "node-b-health" {
    type = "Probe"
    depends_on = ["node-b"]
    properties = {
      target = "node-b"
      type = "tcp"
      address = "node-b.${var.namespace}.svc.cluster.local"
      port = 9000
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
  asset "node-c-health" {
    type = "Probe"
    depends_on = ["node-c"]
    properties = {
      target = "node-c"
      type = "tcp"
      address = "node-c.${var.namespace}.svc.cluster.local"
      port = 9000
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
  asset "monofs-fetcher-health" {
    type = "Probe"
    depends_on = ["monofs-fetcher"]
    properties = {
      target = "monofs-fetcher"
      type = "tcp"
      address = "monofs-fetcher.${var.namespace}.svc.cluster.local"
      port = 9200
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
  asset "fetcher-b-health" {
    type = "Probe"
    depends_on = ["fetcher-b"]
    properties = {
      target = "fetcher-b"
      type = "tcp"
      address = "fetcher-b.${var.namespace}.svc.cluster.local"
      port = 9200
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
  asset "monofs-s3-health" {
    type = "Probe"
    depends_on = ["monofs-s3"]
    properties = {
      target = "monofs-s3"
      type = "http"
      url = "http://monofs-s3.${var.namespace}.svc.cluster.local:9000/healthz"
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
}
