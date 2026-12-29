package com.jalvidyut.gridops.identity;

import java.util.Optional;
import java.util.UUID;
import org.springframework.data.jpa.repository.JpaRepository;

public interface PlantRepository extends JpaRepository<Plant, UUID> {
    Optional<Plant> findByCode(String code);
}
