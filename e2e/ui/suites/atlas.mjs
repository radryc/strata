export default {
  name: "atlas",
  tests: [
    {
      name: "atlas control plane and gateway health endpoints",
      catalog: ["ATL-01", "ATL-02", "ATLGW-01", "JRN-ATL-01"],
      priority: "P0",
      tags: ["smoke", "atlas"],
      anonymous: true,
      async run(ctx) {
        const ready = await ctx.apiRequest("atlas", "/readyz");
        ctx.assert(ready.status === 200, `atlas /readyz returned ${ready.status}`);
        const gw = await ctx.apiRequest("atlasGateway", "/healthz");
        ctx.assert([200, 401, 404].includes(gw.status), `atlas-gateway /healthz returned ${gw.status}`);
      },
    },
  ],
};
