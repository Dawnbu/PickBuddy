FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /server
COPY pom.xml .
COPY src src
RUN --mount=type=cache,target=/root/.m2 mvn -B -ntp package

FROM eclipse-temurin:21-jre
COPY --from=build /server/target/pickbuddy-server-*.jar /server.jar
CMD ["java","-XX:ActiveProcessorCount=4","-Xmx512m","-jar","/server.jar"]
