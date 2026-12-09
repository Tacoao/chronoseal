package fr.chronoseal.capsule.seal;

import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import io.grpc.ManagedChannel;
import io.grpc.netty.shaded.io.grpc.netty.NettyChannelBuilder;
import io.grpc.netty.shaded.io.netty.channel.ChannelOption;

@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(SealProperties.class)
public class SealGrpcConfiguration {

    @Bean(destroyMethod = "shutdown")
    public ManagedChannel sealChannel(SealProperties properties) {
        // Pas de TLS ici, c'est le mTLS d'Istio qui chiffre dans le cluster.
        return NettyChannelBuilder.forAddress(properties.host(), properties.port())
                .withOption(ChannelOption.CONNECT_TIMEOUT_MILLIS, Math.toIntExact(properties.connectTimeout().toMillis()))
                .usePlaintext()
                .build();
    }
}
