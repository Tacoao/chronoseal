package fr.chronoseal.capsule.seal;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.io.IOException;
import java.net.ServerSocket;
import java.time.Duration;
import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import io.grpc.ManagedChannel;

class SealGrpcConfigurationTest {

    private final SealGrpcConfiguration configuration = new SealGrpcConfiguration();
    private ManagedChannel channel;

    @AfterEach
    void tearDown() {
        if (channel != null) {
            channel.shutdownNow();
        }
    }

    @Test
    void targetsConfiguredHostAndPort() {
        channel = configuration.sealChannel(properties("seal-service", 50051));

        assertThat(channel.authority()).isEqualTo("seal-service:50051");
    }

    @Test
    void reportsUnavailableWhenNothingListens() throws IOException {
        channel = configuration.sealChannel(properties("127.0.0.1", freePort()));
        GrpcSealClient client = new GrpcSealClient(channel, properties("127.0.0.1", 0));

        assertThatThrownBy(() -> client.seal(UUID.randomUUID(), "m", Instant.now().plusSeconds(60)))
                .isInstanceOf(SealServiceUnavailableException.class)
                .hasMessageContaining("UNAVAILABLE");
    }

    private static SealProperties properties(String host, int port) {
        return new SealProperties(host, port, Duration.ofSeconds(1), Duration.ofSeconds(2));
    }

    private static int freePort() throws IOException {
        try (ServerSocket socket = new ServerSocket(0)) {
            return socket.getLocalPort();
        }
    }
}
