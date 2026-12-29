package com.jalvidyut.gridops.identity;

import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface UserPlantRoleRepository extends JpaRepository<UserPlantRole, UUID> {
    @Query("""
        select upr from UserPlantRole upr
        where upr.userId = :userId
          and upr.plantId = :plantId
          and upr.validFrom <= :now
          and (upr.validUntil is null or upr.validUntil > :now)
        """)
    List<UserPlantRole> findActiveByUserAndPlant(
            @Param("userId") UUID userId,
            @Param("plantId") UUID plantId,
            @Param("now") Instant now
    );
}
