// Command strata is the thin local installer for the Strata Helm chart.
//
// It wraps kind/k3d, ingress setup, image loading, and helm so a developer can
// run one command:
//
//	strata up                 // kind + ingress + published chart
//	strata up --local         // build sibling images, load them, then install
//	strata up --cluster k3d   // k3s parity (Traefik + local-path)
//	strata status
//	strata down
package main

import (
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

const defaultRegistry = "ghcr.io/radryc/strata"

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(2)
	}
	cmd, args := os.Args[1], os.Args[2:]
	var err error
	switch cmd {
	case "up":
		err = cmdUp(args)
	case "status":
		err = cmdStatus(args)
	case "down":
		err = cmdDown(args)
	case "version", "--version", "-v":
		fmt.Println("strata dev")
	case "help", "--help", "-h":
		usage()
	default:
		fmt.Fprintf(os.Stderr, "unknown command %q\n\n", cmd)
		usage()
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		os.Exit(1)
	}
}

func usage() {
	fmt.Print(`strata — portable Strata installer

Usage:
  strata up [flags]       create a cluster (optional) and install the chart
  strata status [flags]   show the release, pods, and ingress
  strata down [flags]     uninstall the release (and optionally the cluster)
  strata version

Common flags:
  --namespace string      release namespace (default "strata")
  --kubeconfig string     kubeconfig for an existing cluster
  --dry-run               print commands without executing them

Up flags:
  --cluster string        kind | k3d | existing (default "kind")
  --name string           kind/k3d cluster name (default "strata-dev")
  --chart string          chart path or OCI reference (default "deploy/helm/strata")
  --version string        chart version (OCI charts)
  --values string         values file
  --registry string       image registry prefix (default "` + defaultRegistry + `")
  --tag string            image tag (default "latest"; --local uses "dev")
  --ingress-class string  ingress class (default nginx for kind, traefik for k3d)
  --local                 build sibling images and load them before installing
  --skip-cluster          do not create the kind/k3d cluster
  --skip-metrics-server   do not install metrics-server on kind
  --no-wait               do not wait for the release to become ready

Down flags:
  --cluster string        kind | k3d | existing
  --name string           cluster name
  --delete-cluster        delete the kind/k3d cluster after uninstalling
`)
}

type common struct {
	namespace  string
	kubeconfig string
	dryRun     bool
}

func addCommon(fs *flag.FlagSet, c *common) {
	fs.StringVar(&c.namespace, "namespace", "strata", "release namespace")
	fs.StringVar(&c.kubeconfig, "kubeconfig", "", "kubeconfig for an existing cluster")
	fs.BoolVar(&c.dryRun, "dry-run", false, "print commands without executing them")
}

type target struct {
	cluster    string
	name       string
	kubeconfig string
	kubeCtx    string
}

func newTarget(cluster, name, kubeconfig string) (target, error) {
	switch cluster {
	case "kind", "k3d", "existing":
	default:
		return target{}, fmt.Errorf("unknown --cluster %q (use kind, k3d, or existing)", cluster)
	}
	t := target{cluster: cluster, name: name, kubeconfig: kubeconfig}
	if kubeconfig == "" {
		switch cluster {
		case "kind":
			t.kubeCtx = "kind-" + name
		case "k3d":
			t.kubeCtx = "k3d-" + name
		}
	}
	return t, nil
}

func (t target) helmFlags() []string {
	var out []string
	if t.kubeconfig != "" {
		out = append(out, "--kubeconfig", t.kubeconfig)
	} else if t.kubeCtx != "" {
		out = append(out, "--kube-context", t.kubeCtx)
	}
	return out
}

func (t target) kubectlFlags() []string {
	var out []string
	if t.kubeconfig != "" {
		out = append(out, "--kubeconfig", t.kubeconfig)
	} else if t.kubeCtx != "" {
		out = append(out, "--context", t.kubeCtx)
	}
	return out
}

func cmdUp(args []string) error {
	fs := flag.NewFlagSet("up", flag.ContinueOnError)
	var c common
	addCommon(fs, &c)
	cluster := fs.String("cluster", "kind", "kind | k3d | existing")
	name := fs.String("name", "strata-dev", "kind/k3d cluster name")
	chart := fs.String("chart", filepath.Join("deploy", "helm", "strata"), "chart path or OCI reference")
	version := fs.String("version", "", "chart version")
	values := fs.String("values", "", "values file")
	registry := fs.String("registry", defaultRegistry, "image registry prefix")
	tag := fs.String("tag", "latest", "image tag")
	ingressClass := fs.String("ingress-class", "", "ingress class")
	local := fs.Bool("local", false, "build and load local images")
	skipCluster := fs.Bool("skip-cluster", false, "do not create the cluster")
	skipMetricsServer := fs.Bool("skip-metrics-server", false, "do not install metrics-server on kind")
	noWait := fs.Bool("no-wait", false, "do not wait for readiness")
	if err := fs.Parse(args); err != nil {
		return err
	}
	t, err := newTarget(*cluster, *name, c.kubeconfig)
	if err != nil {
		return err
	}
	class := *ingressClass
	if class == "" {
		switch t.cluster {
		case "kind":
			class = "nginx"
		case "k3d":
			class = "traefik"
		}
	}
	if *local && *tag == "latest" {
		*tag = "dev"
	}

	if !*skipCluster {
		switch t.cluster {
		case "kind":
			if err := ensureKind(*name, filepath.Join("deploy", "kind", "cluster.yaml"), c.dryRun); err != nil {
				return err
			}
			if class == "nginx" {
				if err := ensureIngressNginx(t, c.dryRun); err != nil {
					return err
				}
			}
			// k8s-top (core-sre) and the cost/coverage dashboards read the
			// metrics API. Kind does not ship metrics-server; install it and
			// accept the self-signed kubelet certificate before the Helm
			// post-install job reconciles the partition.
			if !*skipMetricsServer {
				if err := ensureMetricsServer(t, c.dryRun); err != nil {
					return err
				}
			}
		case "k3d":
			if err := ensureK3d(filepath.Join("deploy", "k3d", "cluster.yaml"), *name, c.dryRun); err != nil {
				return err
			}
		}
	}

	if *local {
		if err := buildLocalImages(*registry, *tag, t.cluster, *name, c.dryRun); err != nil {
			return err
		}
	}

	helmArgs := []string{"upgrade", "--install", "strata", *chart,
		"--namespace", c.namespace, "--create-namespace",
		"--set", fmt.Sprintf("images.registry=%s", *registry),
		"--set", fmt.Sprintf("images.tag=%s", *tag),
	}
	if class != "" {
		helmArgs = append(helmArgs, "--set", fmt.Sprintf("ingress.className=%s", class))
	}
	if *version != "" {
		helmArgs = append(helmArgs, "--version", *version)
	}
	if *values != "" {
		helmArgs = append(helmArgs, "--values", *values)
	}
	helmArgs = append(helmArgs, t.helmFlags()...)
	if !*noWait {
		helmArgs = append(helmArgs, "--wait", "--timeout", "10m")
	}
	if err := run(c.dryRun, "helm", helmArgs...); err != nil {
		return err
	}

	fmt.Println("\nStrata installed.")
	if t.cluster == "kind" {
		fmt.Println("Add to /etc/hosts: 127.0.0.1 guardian.strata.local monofs.strata.local doctor.strata.local grafana.strata.local prometheus.strata.local authentik.strata.local kestrel.strata.local")
	}
	return printStatus(c.namespace, t, c.dryRun)
}

func cmdStatus(args []string) error {
	fs := flag.NewFlagSet("status", flag.ContinueOnError)
	var c common
	addCommon(fs, &c)
	cluster := fs.String("cluster", "kind", "kind | k3d | existing")
	name := fs.String("name", "strata-dev", "kind/k3d cluster name")
	if err := fs.Parse(args); err != nil {
		return err
	}
	t, err := newTarget(*cluster, *name, c.kubeconfig)
	if err != nil {
		return err
	}
	return printStatus(c.namespace, t, c.dryRun)
}

func printStatus(namespace string, t target, dryRun bool) error {
	fmt.Println("\n== release ==")
	if err := run(dryRun, "helm", append([]string{"status", "strata", "--namespace", namespace}, t.helmFlags()...)...); err != nil {
		return err
	}
	fmt.Println("\n== pods ==")
	if err := run(dryRun, "kubectl", append([]string{"-n", namespace, "get", "pods"}, t.kubectlFlags()...)...); err != nil {
		return err
	}
	fmt.Println("\n== ingress ==")
	_ = run(dryRun, "kubectl", append([]string{"-n", namespace, "get", "ingress"}, t.kubectlFlags()...)...)
	return nil
}

func cmdDown(args []string) error {
	fs := flag.NewFlagSet("down", flag.ContinueOnError)
	var c common
	addCommon(fs, &c)
	cluster := fs.String("cluster", "kind", "kind | k3d | existing")
	name := fs.String("name", "strata-dev", "kind/k3d cluster name")
	deleteCluster := fs.Bool("delete-cluster", false, "delete the kind/k3d cluster")
	if err := fs.Parse(args); err != nil {
		return err
	}
	t, err := newTarget(*cluster, *name, c.kubeconfig)
	if err != nil {
		return err
	}
	if err := run(c.dryRun, "helm", append([]string{"uninstall", "strata", "--namespace", c.namespace}, t.helmFlags()...)...); err != nil {
		fmt.Fprintf(os.Stderr, "warning: helm uninstall failed: %v\n", err)
	}
	if *deleteCluster {
		switch t.cluster {
		case "kind":
			return run(c.dryRun, "kind", "delete", "cluster", "--name", *name)
		case "k3d":
			return run(c.dryRun, "k3d", "cluster", "delete", *name)
		}
	}
	return nil
}

func ensureKind(name, config string, dryRun bool) error {
	if kindClusterExists(name) {
		fmt.Printf("kind cluster %q already exists\n", name)
		return nil
	}
	return run(dryRun, "kind", "create", "cluster", "--name", name, "--config", config)
}

func kindClusterExists(name string) bool {
	out, err := exec.Command("kind", "get", "clusters").Output()
	if err != nil {
		return false
	}
	for _, line := range strings.Split(string(out), "\n") {
		if strings.TrimSpace(line) == name {
			return true
		}
	}
	return false
}

func ensureK3d(config, name string, dryRun bool) error {
	out, _ := exec.Command("k3d", "cluster", "list", "--no-headers").Output()
	for _, line := range strings.Split(string(out), "\n") {
		if strings.HasPrefix(strings.TrimSpace(line), name+" ") {
			fmt.Printf("k3d cluster %q already exists\n", name)
			return nil
		}
	}
	return run(dryRun, "k3d", "cluster", "create", "--config", config)
}

func ensureIngressNginx(t target, dryRun bool) error {
	const manifest = "https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/kind/deploy.yaml"
	if err := run(dryRun, "kubectl", append([]string{"apply", "-f", manifest}, t.kubectlFlags()...)...); err != nil {
		return err
	}
	return run(dryRun, "kubectl", append([]string{"-n", "ingress-nginx", "wait", "--for=condition=ready", "pod",
		"--selector=app.kubernetes.io/component=controller", "--timeout=180s"}, t.kubectlFlags()...)...)
}

func ensureMetricsServer(t target, dryRun bool) error {
	const manifest = "https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml"
	if err := run(dryRun, "kubectl", append([]string{"apply", "-f", manifest}, t.kubectlFlags()...)...); err != nil {
		return err
	}
	// kind kubelets present self-signed certificates.
	_ = run(dryRun, "kubectl", append([]string{"-n", "kube-system", "patch", "deploy", "metrics-server",
		"--type=json", "-p",
		`[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]`},
		t.kubectlFlags()...)...)
	return run(dryRun, "kubectl", append([]string{"-n", "kube-system", "rollout", "status",
		"deploy/metrics-server", "--timeout=180s"}, t.kubectlFlags()...)...)
}

func buildLocalImages(registry, tag, cluster, name string, dryRun bool) error {
	script := filepath.Join("scripts", "local-images.sh")
	if _, err := os.Stat(script); err != nil {
		return fmt.Errorf("%s not found; run from the strata checkout", script)
	}
	cmd := exec.Command("bash", script)
	cmd.Env = append(os.Environ(),
		"STRATA_IMAGE_REGISTRY="+registry,
		"STRATA_IMAGE_TAG="+tag,
		"STRATA_CLUSTER="+cluster,
		"STRATA_CLUSTER_NAME="+name,
	)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	fmt.Printf("+ STRATA_IMAGE_REGISTRY=%s STRATA_IMAGE_TAG=%s STRATA_CLUSTER=%s STRATA_CLUSTER_NAME=%s bash %s\n", registry, tag, cluster, name, script)
	if dryRun {
		return nil
	}
	return cmd.Run()
}

func run(dryRun bool, name string, args ...string) error {
	fmt.Printf("+ %s %s\n", name, strings.Join(args, " "))
	if dryRun {
		return nil
	}
	cmd := exec.Command(name, args...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}
