package example;

import jakarta.ws.rs.GET;
import jakarta.ws.rs.Path;

@Path("/orders/42")
public class Orders {
    @GET
    public String order() {
        return "shipped";
    }
}
